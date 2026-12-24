#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 学习个人助理 —— 本地小工作台

模块：首页（每日记录）、学习区（文件浏览与预览）、笔记本（Markdown 笔记）、站点（收藏）、日志（操作记录）
只用 Python 标准库，不装任何依赖。端口 8888。
"""

import base64
import csv
import hashlib
import io
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import uuid
import zipfile
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

PORT = 8888
BASE = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE, 'static')
_IS_EMBEDDED_SKILL = os.path.isfile(os.path.join(os.path.dirname(BASE), 'SKILL.md'))
DATA_DIR = (
    os.path.expanduser('~/.shiyuanskill/workbench-data')
    if _IS_EMBEDDED_SKILL
    else os.path.join(BASE, 'data')
)
NOTE_DIR = os.path.join(DATA_DIR, 'notes') if _IS_EMBEDDED_SKILL else os.path.join(BASE, '笔记本')
TRASH_DIR = os.path.join(NOTE_DIR, '.回收站')
SETTINGS_FILE = os.path.join(DATA_DIR, 'settings.json')
DAILY_FILE = os.path.join(DATA_DIR, 'daily.json')
SITES_FILE = os.path.join(DATA_DIR, 'sites.json')
SITE_COVER_DIR = os.path.join(DATA_DIR, 'site-covers')
LOG_FILE = os.path.join(DATA_DIR, 'logs.jsonl')

MAX_COVER_BYTES = 6 * 1024 * 1024  # 站点封面图上限 6MB

MAX_TEXT_PREVIEW = 400 * 1024      # 文本预览最大读取量
MAX_NOTE_SIZE = 2 * 1024 * 1024    # 单篇笔记上限
MAX_LOG_LINES = 1000
MAX_TEXT_WRITE = 4 * 1024 * 1024     # 就地编辑写入上限
MAX_SEARCH_HITS = 200

NOTE_COLORS = ['clay', 'navy', 'moss', 'plum', 'teal', 'sand',
               'rose', 'indigo', 'olive', 'mint', 'cocoa', 'slate']

TEXT_EXT = {'.md', '.markdown', '.txt', '.json', '.py', '.js', '.ts', '.tsx', '.jsx',
            '.html', '.htm', '.css', '.scss', '.yml', '.yaml', '.toml', '.ini', '.cfg',
            '.sh', '.command', '.csv', '.tsv', '.xml', '.svg', '.log', '.env', '.gitignore'}
IMAGE_EXT = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp', '.ico', '.tiff', '.tif', '.heic', '.avif'}
VIDEO_EXT = {'.mp4', '.m4v', '.mov', '.webm', '.ogv', '.mkv', '.avi', '.wmv', '.flv',
             '.3gp', '.ts', '.mts', '.m2ts'}
AUDIO_EXT = {'.mp3', '.wav', '.m4a', '.aac', '.flac', '.ogg', '.oga', '.opus',
             '.aiff', '.aif', '.wma', '.amr', '.ape', '.caf'}
PDF_EXT = {'.pdf'}
HTML_EXT = {'.html', '.htm', '.xhtml'}
HTML_EXTS = HTML_EXT
MD_EXT = {'.md', '.markdown'}
SHEET_EXT = {'.csv', '.tsv', '.xlsx', '.xlsm'}
SLIDE_EXT = {'.pptx', '.pptm'}
DOC_EXT = {'.doc', '.docx', '.rtf', '.odt', '.webarchive'}
CACHE_DIR = os.path.join(DATA_DIR, '.cache')


# ---------------------------------------------------------------- 基础工具

def ensure_dirs():
    for d in (DATA_DIR, STATIC_DIR, NOTE_DIR, TRASH_DIR):
        os.makedirs(d, exist_ok=True)


def now_ms():
    return int(time.time() * 1000)


def read_json(path, default):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def today_str():
    return time.strftime('%Y-%m-%d')


def load_settings():
    s = read_json(SETTINGS_FILE, {})
    default_root = (
        (_read_skill_config_study_root() or os.path.expanduser('~/Desktop/学习区'))
        if _IS_EMBEDDED_SKILL
        else os.path.dirname(BASE)
    )
    root = s.get('root') or default_root
    if not _IS_EMBEDDED_SKILL and not os.path.isdir(root):
        root = default_root
    s['root'] = os.path.abspath(root)
    roots = s.get('roots')
    if not isinstance(roots, list) or not roots:
        roots = [{'path': s['root'], 'name': os.path.basename(s['root']) or '根目录'}]
    clean = []
    for r in roots:
        if not isinstance(r, dict) or not r.get('path'):
            continue
        p = os.path.abspath(os.path.expanduser(str(r['path'])))
        clean.append({'path': p, 'name': str(r.get('name') or os.path.basename(p) or '根目录')})
    if not any(r['path'] == s['root'] for r in clean):
        clean.insert(0, {'path': s['root'], 'name': os.path.basename(s['root']) or '根目录'})
    s['roots'] = clean
    return s


def save_settings(patch):
    s = load_settings()
    if isinstance(patch.get('root'), str) and patch['root'].strip():
        cand = os.path.abspath(os.path.expanduser(patch['root'].strip()))
        if os.path.isdir(cand):
            s['root'] = cand
            if not any(r['path'] == cand for r in s['roots']):
                s['roots'].append({'path': cand, 'name': os.path.basename(cand) or '根目录'})
    write_json(SETTINGS_FILE, s)
    return s


def append_log(action, target='', detail='', result='ok'):
    entry = {
        'ts': now_ms(),
        'time': time.strftime('%Y-%m-%d %H:%M:%S'),
        'action': action,
        'target': target or '',
        'detail': detail or '',
        'result': result,
    }
    try:
        with open(LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(json.dumps(entry, ensure_ascii=False) + '\n')
    except OSError:
        pass
    return entry


def read_logs():
    if not os.path.exists(LOG_FILE):
        return []
    items = []
    try:
        with open(LOG_FILE, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    items.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        return []
    items.reverse()
    if len(items) > MAX_LOG_LINES:
        items = items[:MAX_LOG_LINES]
    return items


def human_size(n):
    if n is None:
        return ''
    units = ['B', 'KB', 'MB', 'GB', 'TB']
    v = float(n)
    i = 0
    while v >= 1024 and i < len(units) - 1:
        v /= 1024.0
        i += 1
    if i == 0:
        return '%d B' % int(v)
    return ('%.1f' % v).rstrip('0').rstrip('.') + ' ' + units[i]


# ---------------------------------------------------------------- 路径安全

def safe_join_under_root(rel):
    """把相对路径解析到 root 下，越界一律拒绝。"""
    root = load_settings()['root']
    rel = (rel or '').strip()
    rel = rel.lstrip('/')
    target = os.path.abspath(os.path.join(root, rel)) if rel else root
    if target != root and not target.startswith(root + os.sep):
        raise ValueError('路径超出根目录范围')
    return root, target


def rel_to_root(path):
    root = load_settings()['root']
    if not root.endswith(os.sep):
        root_sep = root + os.sep
    else:
        root_sep = root
    if path == root:
        return ''
    if path.startswith(root_sep):
        return path[len(root_sep):]
    return path


# ---------------------------------------------------------------- 笔记本存储
# 磁盘格式：每篇一个 .md 文件，开头一段 ---- 包起来的元信息，正文在后面。
# 好处是文件本身能直接看、能进 git，删了也能从回收站文件夹里捡回来。

FRONT_KEYS = ('id', 'title', 'category', 'color', 'createdAt', 'updatedAt', 'tags', 'pinned')


def _safe_filename(name):
    name = re.sub(r'[\\/:\*\?"<>\|\n\r\t]', ' ', name or '')
    name = re.sub(r'\s+', ' ', name).strip()
    return name[:60] or '未命名笔记'


def _note_path(title, note_id):
    return os.path.join(NOTE_DIR, '%s -- %s.md' % (_safe_filename(title), note_id))


def parse_note_file(path):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            raw = f.read()
    except OSError:
        return None
    meta, body = {}, raw
    if raw.startswith('---\n'):
        end = raw.find('\n---\n', 4)
        if end != -1:
            head = raw[4:end]
            body = raw[end + 5:]
            for line in head.splitlines():
                if ':' not in line:
                    continue
                k, v = line.split(':', 1)
                k = k.strip()
                if k in FRONT_KEYS:
                    v = v.strip()
                    if k in ('createdAt', 'updatedAt', 'pinned'):
                        try:
                            v = int(v)
                        except ValueError:
                            v = 0
                    meta[k] = v
    else:
        meta['id'] = 'nb_' + uuid.uuid4().hex[:10]
        meta['title'] = os.path.splitext(os.path.basename(path))[0]
        meta['createdAt'] = int(os.path.getmtime(path) * 1000)
        meta['updatedAt'] = meta['createdAt']

    meta.setdefault('title', os.path.splitext(os.path.basename(path))[0])
    meta.setdefault('category', '')
    meta.setdefault('color', 'navy')
    meta.setdefault('createdAt', int(os.path.getmtime(path) * 1000))
    meta.setdefault('updatedAt', meta['createdAt'])
    meta.setdefault('pinned', 0)
    meta['content'] = body
    meta['_file'] = os.path.basename(path)
    meta['size'] = len(body.encode('utf-8'))
    meta['chars'] = len(re.sub(r'\s', '', body))
    return meta


def write_note_file(note):
    lines = ['---']
    for k in ('id', 'title', 'category', 'color', 'createdAt', 'updatedAt', 'tags', 'pinned'):
        if k in note and note[k] not in (None, ''):
            lines.append('%s: %s' % (k, note[k]))
    lines.append('---')
    lines.append('')
    text = '\n'.join(lines) + (note.get('content') or '')
    with open(note['_abs'], 'w', encoding='utf-8') as f:
        f.write(text)


def list_notes(folder=NOTE_DIR):
    out = []
    if not os.path.isdir(folder):
        return out
    for name in os.listdir(folder):
        if not name.lower().endswith('.md'):
            continue
        p = os.path.join(folder, name)
        if not os.path.isfile(p):
            continue
        n = parse_note_file(p)
        if n:
            n['_abs'] = p
            out.append(n)
    out.sort(key=lambda n: n.get('updatedAt') or 0, reverse=True)
    return out


def find_note(note_id, folder=NOTE_DIR):
    for n in list_notes(folder):
        if n.get('id') == note_id:
            return n
    return None


def note_summary(n):
    text = (n.get('content') or '').replace('\r', '')
    preview = re.sub(r'[#>*`\-\[\]\(\)!]', '', text)
    preview = re.sub(r'\s+', ' ', preview).strip()
    return {
        'id': n['id'],
        'title': n.get('title') or '未命名笔记',
        'category': n.get('category') or '',
        'color': n.get('color') or 'navy',
        'createdAt': n.get('createdAt') or 0,
        'updatedAt': n.get('updatedAt') or 0,
        'chars': n.get('chars') or 0,
        'pinned': 1 if n.get('pinned') else 0,
        'preview': preview[:90],
    }


def load_notes_state():
    notes = list_notes()
    cats = read_json(os.path.join(DATA_DIR, 'note-cats.json'), {}).get('categories', [])
    seen = set()
    for n in notes:
        c = n.get('category')
        if c and c not in seen:
            seen.add(c)
            if c not in cats:
                cats.append(c)
    return notes, cats


def save_note_cats(cats):
    cats = [c.strip() for c in cats if isinstance(c, str) and c.strip()]
    write_json(os.path.join(DATA_DIR, 'note-cats.json'), {'categories': cats})
    return cats


def unique_note_path(title, note_id, exclude=None):
    base = _note_path(title, note_id)
    if not os.path.exists(base) or (exclude and os.path.abspath(base) == os.path.abspath(exclude)):
        return base
    stem, ext = os.path.splitext(base)
    i = 2
    while os.path.exists('%s-%d%s' % (stem, i, ext)):
        i += 1
    return '%s-%d%s' % (stem, i, ext)


# ---------------------------------------------------------------- 站点存储

def load_sites():
    data = read_json(SITES_FILE, {'version': 1, 'cats': [], 'items': []})
    data.setdefault('cats', [])
    data.setdefault('items', [])
    return data


def save_sites(data):
    write_json(SITES_FILE, data)


# ---------------------------------------------------------------- 站点封面

def _cover_dir():
    os.makedirs(SITE_COVER_DIR, exist_ok=True)
    return SITE_COVER_DIR


def save_cover_dataurl(site_id, data_url):
    """把前端传来的 dataURL 存成文件，返回文件名。"""
    m = re.match(r'^data:image/(png|jpeg|jpg|webp|gif);base64,(.+)$',
                 data_url or '', re.I | re.S)
    if not m:
        raise ValueError('封面图格式没认出来，换一张 png / jpg 试试')
    ext = {'png': '.png', 'jpeg': '.jpg', 'jpg': '.jpg', 'webp': '.webp', 'gif': '.gif'}[m.group(1).lower()]
    try:
        raw = base64.b64decode(m.group(2), validate=False)
    except Exception:
        raise ValueError('封面图数据坏了，重新选一张')
    if len(raw) > MAX_COVER_BYTES:
        raise ValueError('封面图太大了，控制在 6MB 以内')
    name = site_id + ext
    with open(os.path.join(_cover_dir(), name), 'wb') as f:
        f.write(raw)
    return name


def drop_cover(name):
    if not name:
        return
    p = os.path.join(SITE_COVER_DIR, os.path.basename(name))
    try:
        if os.path.isfile(p):
            os.remove(p)
    except OSError:
        pass


# ---------------------------------------------------------------- 每日记录

def load_daily():
    return read_json(DAILY_FILE, {'version': 1, 'days': {}})


def save_daily(data):
    write_json(DAILY_FILE, data)


# ---------------------------------------------------------------- 预览与文档转换

def kind_of(ext):
    """按扩展名判定预览方式。"""
    if ext in IMAGE_EXT:
        return 'image'
    if ext in VIDEO_EXT:
        return 'video'
    if ext in AUDIO_EXT:
        return 'audio'
    if ext in PDF_EXT:
        return 'pdf'
    if ext in HTML_EXT:
        return 'html'
    if ext in MD_EXT:
        return 'markdown'
    if ext in SHEET_EXT:
        return 'sheet'
    if ext in SLIDE_EXT:
        return 'slide'
    if ext in DOC_EXT:
        return 'doc'
    if ext in TEXT_EXT:
        return 'text'
    return 'binary'


def _cache_path(key, suffix):
    os.makedirs(CACHE_DIR, exist_ok=True)
    return os.path.join(CACHE_DIR, key + suffix)


def _stat_key(path, ext):
    st = os.stat(path)
    raw = '%s|%d|%d' % (path, int(st.st_mtime), st.st_size)
    return hashlib.md5(raw.encode('utf-8')).hexdigest()[:24], ext


def _strip_scripts(html):
    html = re.sub(r'(?is)<script\b.*?</script>', '', html)
    html = re.sub(r'(?is)<meta\b[^>]*>', '', html)
    html = re.sub(r'(?is)<link\b[^>]*>', '', html)
    return html


def doc_to_html(path):
    """doc/docx/rtf/odt → 干净 HTML 片段。优先 LibreOffice，其次 macOS 自带的 textutil。"""
    key, _ = _stat_key(path, '.html')
    cache = _cache_path(key, '.html')
    if os.path.isfile(cache):
        try:
            with open(cache, 'r', encoding='utf-8') as f:
                return f.read()
        except OSError:
            pass

    lo = None
    for cand in ('/Applications/LibreOffice.app/Contents/MacOS/soffice', 'soffice', 'libreoffice'):
        if os.path.exists(cand) or shutil.which(cand):
            lo = cand
            break

    tmpdir = tempfile.mkdtemp(prefix='aistudy-doc-')
    try:
        if lo:
            subprocess.run([lo, '--headless', '--convert-to', 'html',
                            '--outdir', tmpdir, path],
                           capture_output=True, timeout=90)
            out = os.path.join(tmpdir, os.path.splitext(os.path.basename(path))[0] + '.html')
            source = out if os.path.isfile(out) else None
            base_dir = tmpdir
        else:
            source = None
            base_dir = tmpdir

        if not source:
            if not shutil.which('textutil'):
                raise RuntimeError('这台机器上既没有 LibreOffice 也没有 textutil，这类文档打不开。\n'
                                   '用右键「用默认程序打开」看，或者 brew install --cask libreoffice 装上就能在页面里看。')
            out = os.path.join(tmpdir, 'out.html')
            proc = subprocess.run(['textutil', '-convert', 'html', '-output', out, path],
                                  capture_output=True, timeout=90)
            if proc.returncode != 0 or not os.path.isfile(out):
                err = (proc.stderr or b'').decode('utf-8', 'replace').strip()
                raise RuntimeError('转换失败：' + (err or '没有输出'))
            source = out

        with open(source, 'r', encoding='utf-8', errors='replace') as f:
            raw = f.read()

        # 图片内联成 data URI：缓存目录里不留散文件，iframe 里也能正常显示
        def inline(m):
            src = m.group(2)
            if src.lower().startswith(('http://', 'https://', 'data:')):
                return m.group(0)
            img_path = os.path.join(base_dir, urllib.parse.unquote(src))
            if not os.path.isfile(img_path):
                return ''
            ext = os.path.splitext(img_path)[1].lower().lstrip('.') or 'png'
            mime = {'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'png': 'image/png',
                    'gif': 'image/gif', 'tiff': 'image/tiff', 'tif': 'image/tiff',
                    'bmp': 'image/bmp', 'webp': 'image/webp'}.get(ext, 'image/png')
            try:
                with open(img_path, 'rb') as fh:
                    blob = fh.read()
            except OSError:
                return ''
            if len(blob) > 6 * 1024 * 1024:
                return ''
            return '%s="data:%s;base64,%s"' % (m.group(1), mime,
                                               base64.b64encode(blob).decode('ascii'))

        raw = re.sub(r'(?i)\b(src)\s*=\s*["\']([^"\']+)["\']', inline, raw)

        # 抽出 <style> 和 <body>，丢掉 head 里的杂物
        styles = ''.join(re.findall(r'(?is)<style\b[^>]*>.*?</style>', raw))
        body = raw
        mb = re.search(r'(?is)<body\b[^>]*>(.*?)</body>', raw)
        if mb:
            body = mb.group(1)
        html = _strip_scripts(styles + body)
        if not html.strip():
            html = '<p>这个文档里没有能显示的内容。</p>'
        try:
            with open(cache, 'w', encoding='utf-8') as f:
                f.write(html)
        except OSError:
            pass
        return html
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _col_letter(idx):
    letters = ''
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def sheet_to_html(path, ext):
    """csv/tsv 直接解析；xlsx/xlsm 解 zip 读 sharedStrings + sheet1。"""
    rows = []
    if ext in ('.csv', '.tsv'):
        delim = '\t' if ext == '.tsv' else ','
        with open(path, 'r', encoding='utf-8', errors='replace', newline='') as f:
            sample = f.read(8192)
            f.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=',;\t')
            except csv.Error:
                dialect = csv.excel
            dialect.delimiter = delim
            for i, row in enumerate(csv.reader(f, dialect)):
                rows.append([c for c in row])
                if i >= 500:
                    break
    else:
        try:
            zf = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError):
            raise RuntimeError('这个表格文件解不开，可能不是标准的 xlsx。')
        shared = []
        if 'xl/sharedStrings.xml' in zf.namelist():
            xml = zf.read('xl/sharedStrings.xml').decode('utf-8', 'replace')
            for si in re.findall(r'(?is)<si>(.*?)</si>', xml):
                shared.append(''.join(re.findall(r'(?is)<t[^>]*>(.*?)</t>', si)))
        sheet_name = 'xl/worksheets/sheet1.xml'
        if sheet_name not in zf.namelist():
            candidates = [n for n in zf.namelist() if n.startswith('xl/worksheets/sheet')]
            if not candidates:
                raise RuntimeError('这个工作簿里没有工作表。')
            sheet_name = sorted(candidates)[0]
        xml = zf.read(sheet_name).decode('utf-8', 'replace')
        for row_xml in re.findall(r'(?is)<row\b[^>]*>(.*?)</row>', xml)[:500]:
            cells = []
            for cell in re.findall(r'(?is)<c\b([^>]*)>(.*?)</c>', row_xml):
                attrs, inner = cell
                m = re.search(r'r="([A-Z]+)\d+"', attrs)
                col = 0
                if m:
                    for ch in m.group(1):
                        col = col * 26 + (ord(ch) - 64)
                t = re.search(r't="([^"]+)"', attrs)
                val = ''
                if t and t.group(1) == 'inlineStr':
                    val = ''.join(re.findall(r'(?is)<t[^>]*>(.*?)</t>', inner))
                else:
                    vm = re.search(r'(?is)<v>(.*?)</v>', inner)
                    val = vm.group(1) if vm else ''
                    if t and t.group(1) == 's' and val.isdigit():
                        idx = int(val)
                        val = shared[idx] if idx < len(shared) else ''
                while len(cells) < col - 1:
                    cells.append('')
                cells.append(val)
            rows.append(cells)

    def cell_text(v):
        v = re.sub(r'(?is)<[^>]+>', '', str(v))
        return (v.replace('&lt;', '<').replace('&gt;', '>').replace('&amp;', '&')
                .replace('&quot;', '"').replace('&#39;', "'"))

    if not rows:
        return '<p>这个表格是空的。</p>'
    head, body = rows[0], rows[1:]
    width = max(len(r) for r in rows)
    out = ['<table class="sheet"><thead><tr>']
    for i in range(width):
        out.append('<th>%s</th>' % (cell_text(head[i]) if i < len(head) else ''))
    out.append('</tr></thead><tbody>')
    for r in body:
        out.append('<tr>')
        for i in range(width):
            out.append('<td>%s</td>' % (cell_text(r[i]) if i < len(r) else ''))
        out.append('</tr>')
    out.append('</tbody></table>')
    return ''.join(out)


def slide_to_html(path):
    """pptx 按页抽文字，一页一段。"""
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError):
        raise RuntimeError('这个演示文稿解不开，可能不是标准的 pptx。')
    slides = sorted([n for n in zf.namelist()
                     if re.match(r'ppt/slides/slide\d+\.xml$', n)],
                    key=lambda n: int(re.search(r'(\d+)', os.path.basename(n)).group(1)))
    if not slides:
        raise RuntimeError('这个演示文稿里没有幻灯片。')
    parts = []
    for i, name in enumerate(slides, 1):
        xml = zf.read(name).decode('utf-8', 'replace')
        texts = re.findall(r'(?is)<a:t[^>]*>(.*?)</a:t>', xml)
        lines = [re.sub(r'(?is)<[^>]+>', '', t).strip() for t in texts]
        lines = [l for l in lines if l]
        parts.append('<section class="slide"><div class="slide-no">第 %d 页</div>%s</section>'
                     % (i, ''.join('<p>%s</p>' % l.replace('<', '&lt;') for l in lines)
                        or '<p class="muted">（这一页没有文字）</p>'))
    return '<div class="slides">%s</div>' % ''.join(parts)


def read_text_head(path, limit=MAX_TEXT_PREVIEW):
    size = os.path.getsize(path)
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        text = f.read(limit + 1)
    truncated = len(text) > limit or size > limit
    if len(text) > limit:
        text = text[:limit]
    return text, truncated


# ---------------------------------------------------------------- shiyuanskill 学习区只读解析

import datetime

MASTERY_TIERS = ['见过', '会做', '会变', '讲得出']
ERROR_TYPES = ['概念', '步骤', '读题', '计算', '选法', '规范', '策略']
OUTPUT_DIRS = [
    ('诊断报告', '学情诊断报告'),
    ('辅导手卡', '错题辅导手卡'),
    ('规划', '学习规划打卡表'),
    ('预习卡', '课前预习卡'),
    ('学课记录', '学课讲义'),
    ('实操简报', '错题辅导简报'),
    ('练习记录', '巩固练习卷'),
    ('试卷分析', '试卷分析报告'),
]


def _read_skill_config_study_root():
    """读取 ~/.shiyuanskill/config.json 中的学习区路径（支持单学习者与多位学习者模式）。"""
    cfg_path = os.path.expanduser('~/.shiyuanskill/config.json')
    cfg = read_json(cfg_path, {})
    if not isinstance(cfg, dict):
        return ''
    if cfg.get('多位学习者模式'):
        cur = cfg.get('当前默认') or ''
        smap = cfg.get('学生目录') or {}
        if cur and isinstance(smap, dict) and smap.get(cur):
            return os.path.expanduser(str(smap[cur]))
    for k in ('学习区', 'study_dir', 'root', 'path'):
        val = cfg.get(k)
        if val:
            return os.path.expanduser(str(val))
    return ''


def _study_root():
    """定位包含 档案/产出/原件 的学习区根目录（严格只读解析，自动优先读取 ~/.shiyuanskill/config.json）。"""
    cfg_root = _read_skill_config_study_root()
    if cfg_root and os.path.isdir(cfg_root):
        return cfg_root
    s = load_settings()
    cand = s.get('root') or ''
    if cand and (os.path.isdir(os.path.join(cand, '档案')) or os.path.isdir(os.path.join(cand, '产出'))):
        return cand
    fallback = os.path.join(BASE, '学习区')
    if os.path.isdir(fallback):
        return fallback
    desktop_default = os.path.expanduser('~/Desktop/学习区')
    if os.path.isdir(desktop_default):
        return desktop_default
    return cfg_root or cand or desktop_default


def _tools_dir():
    """工具开发目录：优先读用户学习区下的「工具/」（升级 Skill 永不丢失），兼容程序同级「工具/」。"""
    sr = _study_root()
    cand_sr = os.path.join(sr, '工具')
    if os.path.isdir(cand_sr):
        return os.path.realpath(cand_sr)
    cand_base = os.path.join(BASE, '工具')
    if os.path.isdir(cand_base):
        return os.path.realpath(cand_base)
    return os.path.realpath(cand_sr)


def _read_utf8(path):
    if not os.path.isfile(path):
        return ''
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            return f.read()
    except OSError:
        return ''


def _due_status(date_s):
    """对比日期字符串与今天，返回 overdue / today / soon / ok / none 及天数差。"""
    m = re.search(r'(\d{4}-\d{2}-\d{2})', str(date_s or ''))
    if not m:
        return 'none', None
    try:
        target = datetime.date.fromisoformat(m.group(1))
        today = datetime.date.today()
        delta = (target - today).days
        if delta < 0:
            return 'overdue', delta
        if delta == 0:
            return 'today', 0
        if delta <= 3:
            return 'soon', delta
        return 'ok', delta
    except ValueError:
        return 'none', None


def _parse_md_tables(text):
    """提取 Markdown 中的所有管道表格，返回 list[list[dict]]。"""
    tables = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith('|') and i + 1 < len(lines) and re.match(r'^\|[\s\-:\|]+\|?$', lines[i + 1].strip()):
            headers = [c.strip() for c in line.strip('|').split('|')]
            i += 2
            rows = []
            while i < len(lines) and lines[i].strip().startswith('|'):
                cells = [c.strip() for c in lines[i].strip().strip('|').split('|')]
                row = {}
                for idx, h in enumerate(headers):
                    row[h] = cells[idx] if idx < len(cells) else ''
                rows.append(row)
                i += 1
            tables.append({'headers': headers, 'rows': rows})
        else:
            i += 1
    return tables


def _strip_frontmatter(text):
    meta = {}
    body = text
    if text.startswith('---\n') or text.startswith('---\r\n'):
        m = re.match(r'^---\r?\n(.*?)\r?\n---\r?\n(.*)$', text, re.S)
        if m:
            for line in m.group(1).splitlines():
                if ':' in line:
                    k, v = line.split(':', 1)
                    meta[k.strip()] = v.strip()
            body = m.group(2)
    return meta, body


def _clean_md_inline(s):
    s = re.sub(r'!\[[^\]]*\]\([^)]*\)', '', s or '')
    s = re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', s)
    s = re.sub(r'[*_`]', '', s)
    return re.sub(r'\s+', ' ', s).strip()


def parse_student(study_root):
    raw = _read_utf8(os.path.join(study_root, '档案', '学生.md'))
    data = {'exists': bool(raw), 'basic': {}, 'traits': {'性格': [], '优点': [], '缺点': []}, 'constraints': {}, 'updates': [], 'raw': raw}
    if not raw:
        return data
    sec = ''
    for line in raw.splitlines():
        s = line.strip()
        if s.startswith('## '):
            sec = s[3:].strip()
            continue
        if not s.startswith('- '):
            continue
        item = s[2:].strip()
        if sec == '基本情况':
            if '：' in item or ':' in item:
                k, v = re.split(r'[：:]', item, 1)
                data['basic'][k.strip()] = v.strip()
        elif sec in ('性格', '优点', '缺点'):
            data['traits'][sec].append(_clean_md_inline(item))
        elif sec == '约束':
            if '：' in item or ':' in item:
                k, v = re.split(r'[：:]', item, 1)
                data['constraints'][k.strip()] = v.strip()
        elif sec == '更新日志':
            data['updates'].append(_clean_md_inline(item))
    return data


def parse_mastery(study_root):
    raw = _read_utf8(os.path.join(study_root, '档案', '掌握档位.md'))
    items = []
    counts = {t: 0 for t in MASTERY_TIERS}
    recent_topics = []
    today = datetime.date.today()
    tables = _parse_md_tables(raw)
    if tables:
        for r in tables[0]['rows']:
            tier = r.get('档位', '').strip()
            if tier in counts:
                counts[tier] += 1
            date_s = r.get('判定日期', '')
            dm = re.search(r'(\d{4}-\d{2}-\d{2})', str(date_s or ''))
            if dm:
                try:
                    if (today - datetime.date.fromisoformat(dm.group(1))).days <= 7:
                        recent_topics.append(r.get('知识点', ''))
                except ValueError:
                    pass
            due_state, due_days = _due_status(r.get('下次检测', ''))
            items.append({
                'topic': r.get('知识点', ''),
                'subject': r.get('学科', ''),
                'location': r.get('课本位置', ''),
                'tier': tier,
                'basis': r.get('依据', ''),
                'date': date_s,
                'nextReview': r.get('下次检测', ''),
                'history': r.get('历史', ''),
                'dueStatus': due_state,
                'dueDays': due_days,
            })
    return {
        'items': items,
        'counts': counts,
        'total': len(items),
        'recentCount': len(recent_topics),
        'recentTopics': [t for t in recent_topics if t],
    }


def _parse_ledger_file(path, archived=False):
    raw = _read_utf8(path)
    if not raw:
        return []
    # 切掉条目模板
    raw = re.split(r'^##\s+条目模板\b', raw, maxsplit=1, flags=re.M)[0]
    blocks = re.split(r'(?=^##\s+(?:KN|PD)-\d+)', raw, flags=re.M)
    items = []
    for blk in blocks:
        blk = blk.strip()
        m = re.match(r'^##\s+((?:KN|PD)-\d+)\b', blk)
        if not m:
            continue
        kid = m.group(1)
        entry = {
            'id': kid, 'archived': archived,
            'type': '', 'source': '', 'original': '', 'question': '',
            'subjectGrade': '', 'questionType': '', 'difficulty': '', 'hintStatus': '',
            'topic': '', 'location': '',
            'keyPoint': '', 'method': '', 'errorType': '', 'errorCategory': '',
            'stuckPoint': '', 'status': '', 'nextReview': '',
            'history': [], 'briefPath': '',
        }
        in_history = False
        for line in blk.splitlines()[1:]:
            if re.match(r'^\s{2,}-\s+', line) and in_history:
                h_item = re.sub(r'^\s+-\s+', '', line).strip()
                entry['history'].append(h_item)
                bm = re.search(r'(产出/[^\s）)]+\.md)', h_item)
                if bm:
                    entry['briefPath'] = bm.group(1)
                continue
            s = line.strip()
            if not s.startswith('- '):
                continue
            in_history = False
            kv = s[2:].strip()
            if '：' not in kv and ':' not in kv:
                continue
            k, v = re.split(r'[：:]', kv, 1)
            k, v = k.strip(), v.strip()
            if k == '历次':
                in_history = True
                if v:
                    entry['history'].append(v)
            elif k == '类型':
                entry['type'] = v
            elif k == '来源':
                entry['source'] = v
            elif k == '原件':
                entry['original'] = v
            elif k == '题目':
                entry['question'] = v
            elif k == '学科年级':
                entry['subjectGrade'] = v
            elif k == '题型':
                entry['questionType'] = v
            elif k == '难度':
                entry['difficulty'] = v
            elif k == '知识点':
                entry['topic'] = v
            elif k == '课本位置':
                entry['location'] = v
            elif k == '重难点':
                entry['keyPoint'] = v
            elif k == '方法':
                entry['method'] = v
            elif k == '错误类型':
                entry['errorType'] = v
                for et in ERROR_TYPES:
                    if et in v:
                        entry['errorCategory'] = et
                        break
            elif k == '卡点':
                entry['stuckPoint'] = v
            elif k == '提示情况':
                entry['hintStatus'] = v
            elif k == '状态':
                entry['status'] = v
            elif k == '下次复习':
                entry['nextReview'] = v
        due_state, due_days = _due_status(entry['nextReview'])
        if '关闭' in entry['status'] or archived:
            due_state = 'none'
        entry['dueStatus'] = due_state
        entry['dueDays'] = due_days
        items.append(entry)
    return items


def parse_ledger(study_root):
    active = _parse_ledger_file(os.path.join(study_root, '档案', '错难点台账.md'), archived=False)
    archived = _parse_ledger_file(os.path.join(study_root, '档案', '已掌握归档.md'), archived=True)
    # 补充自动匹配实操简报
    brief_dir = os.path.join(study_root, '产出', '实操简报')
    if os.path.isdir(brief_dir):
        brief_files = os.listdir(brief_dir)
        for item in active + archived:
            if not item['briefPath']:
                for fn in brief_files:
                    if fn.endswith('.md') and item['id'] in fn:
                        item['briefPath'] = '产出/实操简报/' + fn
                        break
    err_counts = {e: 0 for e in ERROR_TYPES}
    pending = 0
    mastered = len(archived)
    for it in active:
        if it['errorCategory'] in err_counts:
            err_counts[it['errorCategory']] += 1
        st = it['status']
        if '讲得出' in st or '关闭' in st:
            mastered += 1
        else:
            pending += 1
    return {
        'items': active,
        'archived': archived,
        'stats': {
            'total': len(active) + len(archived),
            'active': len(active),
            'pending': pending,
            'mastered': mastered,
            'errorTypes': err_counts,
        },
    }


def _parse_step(val):
    raw = (val or '').strip()
    if not raw or raw in ('—', '-', '未', '未开始', '无', '暂无', '未做'):
        return {'done': False, 'skipped': False, 'date': '', 'note': '', 'raw': raw}
    if raw in ('不做', '跳过', '略过', '不学'):
        return {'done': False, 'skipped': True, 'date': '', 'note': '', 'raw': raw}
    dm = re.search(r'(\d{4}-\d{2}-\d{2})', raw)
    date = dm.group(1) if dm else ''
    nm = re.search(r'[（(](.+?)[）)]', raw)
    note = nm.group(1).strip() if nm else ''
    if not date and not note and raw not in ('已做', '已完成', '完成', '是', '✓'):
        note = raw
    return {'done': True, 'skipped': False, 'date': date, 'note': note, 'raw': raw}


def parse_test_scores(study_root):
    """读取 档案/测验记录.md，按日期升序换算百分比，供工作台进步趋势图展示。"""
    raw = _read_utf8(os.path.join(study_root, '档案', '测验记录.md'))
    items = []
    subjects = []
    tables = _parse_md_tables(raw)
    if tables:
        for r in tables[0]['rows']:
            date_s = (r.get('日期') or '').strip()
            subj = (r.get('学科') or '综合').strip()
            title = (r.get('测验名称') or r.get('名称') or '').strip()
            s_raw = (r.get('得分') or '').strip()
            t_raw = (r.get('满分') or '').strip()
            if not s_raw or not t_raw:
                continue
            try:
                score = float(re.sub(r'[^\d.]', '', s_raw))
                total = float(re.sub(r'[^\d.]', '', t_raw))
                if total <= 0:
                    continue
                pct = round(score / total * 100, 1)
            except ValueError:
                continue
            diff_ch = (r.get('难度变化') or '').strip()
            stretch = (r.get('拓展题') or '').strip()
            note = (r.get('备注') or '').strip()
            items.append({
                'date': date_s,
                'subject': subj,
                'title': title or date_s,
                'score': score,
                'total': total,
                'pct': pct,
                'difficultyUp': ('提升' in diff_ch or '提高' in diff_ch or '加难' in diff_ch),
                'difficultyNote': diff_ch,
                'stretch': stretch,
                'note': note,
            })
            if subj and subj not in subjects:
                subjects.append(subj)
    items.sort(key=lambda x: x['date'])
    return {'items': items, 'subjects': subjects}


def parse_progress(study_root):
    raw = _read_utf8(os.path.join(study_root, '档案', '课时进度.md'))
    rows = []
    tables = _parse_md_tables(raw)
    if tables:
        for r in tables[0]['rows']:
            preview = r.get('预习', '')
            learn = r.get('学课', '')
            drill = r.get('练习', '')
            tier = (r.get('掌握档位', '') or '').strip()
            steps = {
                'preview': _parse_step(preview),
                'learn': _parse_step(learn),
                'drill': _parse_step(drill),
            }
            done_steps = sum(1 for s in steps.values() if s['done'])
            skipped_steps = sum(1 for s in steps.values() if s.get('skipped'))
            mastered = tier in ('会变', '讲得出')
            started = done_steps > 0 or (tier not in ('', '—', '-'))
            rows.append({
                'lesson': r.get('课时', ''),
                'subject': r.get('学科', ''),
                'preview': preview,
                'learn': learn,
                'drill': drill,
                'tier': tier,
                'lastDate': r.get('最近一次', ''),
                'note': r.get('备注', ''),
                'steps': steps,
                'doneSteps': done_steps,
                'skippedSteps': skipped_steps,
                'started': started,
                'mastered': mastered,
            })
    return rows


def update_lesson_step(study_root, lesson_name, step_key, status, subject='数学', page=''):
    """把某课时的 预习/学课/练习 状态更新为 todo/done/skip，并安全写回 档案/课时进度.md。"""
    step_col_map = {'preview': '预习', 'learn': '学课', 'drill': '练习'}
    if step_key not in step_col_map:
        raise ValueError('无效的进度环节：%s' % step_key)
    if status not in ('todo', 'done', 'skip'):
        raise ValueError('无效的状态：%s' % status)
    lesson_name = (lesson_name or '').strip()
    if not lesson_name:
        raise ValueError('缺少课时名称')

    prog_path = os.path.join(study_root, '档案', '课时进度.md')
    os.makedirs(os.path.dirname(prog_path), exist_ok=True)
    if os.path.isfile(prog_path):
        with open(prog_path, 'r', encoding='utf-8', errors='replace') as f:
            raw = f.read()
        try:
            shutil.copy2(prog_path, prog_path + '.aistudy-bak')
        except OSError:
            pass
    else:
        raw = '# 课时进度\n\n| 课时 | 学科 | 预习 | 学课 | 练习 | 掌握档位 | 最近一次 | 备注 |\n| --- | --- | --- | --- | --- | --- | --- | --- |\n'

    col_name = step_col_map[step_key]
    new_val = '未' if status == 'todo' else ('不做' if status == 'skip' else (today_str() + '（已完成）'))
    lines = raw.splitlines()
    out_lines = []
    headers = []
    in_table = False
    table_ended = False
    updated = False
    clean_target = re.sub(r'[（(].*?[）)]', '', lesson_name).strip()

    def fmt_row(cells):
        return '| ' + ' | '.join(cells) + ' |'

    for i, line in enumerate(lines):
        s = line.strip()
        if not in_table and s.startswith('|') and i + 1 < len(lines) and re.match(r'^\|[\s\-:\|]+\|?$', lines[i + 1].strip()):
            in_table = True
            headers = [c.strip() for c in s.strip('|').split('|')]
            out_lines.append(line)
            continue
        if in_table and not table_ended:
            if s.startswith('|') and re.match(r'^\|[\s\-:\|]+\|?$', s):
                out_lines.append(line)
                continue
            if s.startswith('|'):
                cells = [c.strip() for c in s.strip('|').split('|')]
                while len(cells) < len(headers):
                    cells.append('')
                row_lesson = cells[headers.index('课时')] if '课时' in headers else ''
                row_clean = re.sub(r'[（(].*?[）)]', '', row_lesson).strip()
                if row_clean and (row_clean == clean_target or clean_target in row_clean or row_clean in clean_target):
                    if col_name in headers:
                        cells[headers.index(col_name)] = new_val
                    if status == 'done' and '最近一次' in headers:
                        cells[headers.index('最近一次')] = today_str()
                    updated = True
                    out_lines.append(fmt_row(cells[:len(headers)]))
                    continue
                out_lines.append(line)
                continue
            else:
                table_ended = True
                if not updated and headers:
                    new_cells = ['' for _ in headers]
                    if '课时' in headers:
                        new_cells[headers.index('课时')] = ('%s（%s）' % (lesson_name, page)) if page else lesson_name
                    if '学科' in headers:
                        new_cells[headers.index('学科')] = subject or '数学'
                    for k, cn in step_col_map.items():
                        if cn in headers:
                            new_cells[headers.index(cn)] = new_val if k == step_key else '未'
                    if '掌握档位' in headers:
                        new_cells[headers.index('掌握档位')] = '—'
                    if '最近一次' in headers:
                        new_cells[headers.index('最近一次')] = today_str() if status == 'done' else '—'
                    out_lines.append(fmt_row(new_cells))
                    updated = True
        out_lines.append(line)

    if in_table and not updated and headers:
        new_cells = ['' for _ in headers]
        if '课时' in headers:
            new_cells[headers.index('课时')] = ('%s（%s）' % (lesson_name, page)) if page else lesson_name
        if '学科' in headers:
            new_cells[headers.index('学科')] = subject or '数学'
        for k, cn in step_col_map.items():
            if cn in headers:
                new_cells[headers.index(cn)] = new_val if k == step_key else '未'
        if '掌握档位' in headers:
            new_cells[headers.index('掌握档位')] = '—'
        if '最近一次' in headers:
            new_cells[headers.index('最近一次')] = today_str() if status == 'done' else '—'
        out_lines.append(fmt_row(new_cells))

    with open(prog_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(out_lines) + '\n')
    append_log('更新课时进度', '%s · %s' % (lesson_name, col_name), new_val, 'ok')
    return {'ok': True, 'lesson': lesson_name, 'step': step_key, 'status': status, 'value': new_val}


def parse_checklist(study_root):
    raw = _read_utf8(os.path.join(study_root, '档案', '自查清单.md'))
    active = []
    habits = []
    notes = []
    sec = ''
    for line in raw.splitlines():
        s = line.strip()
        if s.startswith('## '):
            sec = s[3:].strip()
            continue
        if not sec or not s:
            continue
        if s.startswith('- '):
            text = s[2:].strip()
            rc = ''
            m = re.match(r'^\[([^\]]+)\]\s*(.*)$', text)
            if m:
                rc = m.group(1)
                text = m.group(2)
            streak = ''
            sm = re.search(r'连续达标[：:]\s*(\d+/\d+)', text)
            if sm:
                streak = sm.group(1)
            trigger, action = '', text
            if '→' in text:
                parts = text.split('→', 1)
                trigger = parts[0].strip()
                action = re.sub(r'（来源[：:].*?）$', '', parts[1]).strip()
            entry = {'subject': re.sub(r'（.*?）', '', sec).strip(), 'code': rc,
                     'trigger': trigger, 'action': action, 'raw': text, 'streak': streak}
            if '已养成习惯' in sec:
                habits.append(entry)
            else:
                active.append(entry)
        elif '已养成习惯' not in sec and s.startswith('（') and '暂无' in s:
            notes.append({'subject': re.sub(r'（.*?）', '', sec).strip(), 'note': s.strip('（）')})
    return {'active': active, 'habits': habits, 'notes': notes}


def parse_textbooks(study_root, progress_rows=None):
    tb_dir = os.path.join(study_root, '档案', '课本结构')
    out = []
    if not os.path.isdir(tb_dir):
        return out
    prog_list = progress_rows or []
    for fn in sorted(os.listdir(tb_dir)):
        if not fn.endswith('.md') or fn.startswith('.'):
            continue
        full = os.path.join(tb_dir, fn)
        raw = _read_utf8(full)
        title = os.path.splitext(fn)[0]
        tm = re.search(r'^#\s+(.+)$', raw, re.M)
        if tm:
            title = tm.group(1).strip()
        tables = _parse_md_tables(raw)
        units = []
        cur_unit = ''
        if tables:
            for r in tables[0]['rows']:
                u = r.get('单元', '').strip()
                if u:
                    cur_unit = u
                lesson = r.get('课时', '').strip()
                # 匹配课时进度
                matched = None
                if lesson and lesson != '未解析':
                    for p in prog_list:
                        pl = p['lesson']
                        if lesson in pl or pl.split('（')[0] in lesson:
                            matched = p
                            break
                u_obj = next((x for x in units if x['name'] == cur_unit), None)
                if not u_obj:
                    u_obj = {'name': cur_unit or '未分单元', 'lessons': []}
                    units.append(u_obj)
                u_obj['lessons'].append({
                    'name': lesson,
                    'page': r.get('课本页', ''),
                    'standard': r.get('课标要求', ''),
                    'topic': r.get('核心知识点', ''),
                    'keyPoint': r.get('重难点', ''),
                    'method': r.get('典型方法', ''),
                    'prereq': r.get('先修', ''),
                    'confuse': r.get('易混', ''),
                    'parsed': lesson != '未解析' and bool(r.get('核心知识点', '').strip()),
                    'progress': matched,
                })
        for u_obj in units:
            parsed_lessons = [l for l in u_obj['lessons'] if l['parsed']]
            p_cnt = len(parsed_lessons)
            started_cnt = sum(1 for l in parsed_lessons if l['progress'] and l['progress'].get('started'))
            mastered_cnt = sum(1 for l in parsed_lessons if l['progress'] and l['progress'].get('mastered'))
            step_done = sum((l['progress'].get('doneSteps', 0) if l['progress'] else 0) for l in parsed_lessons)
            step_skipped = sum((l['progress'].get('skippedSteps', 0) if l['progress'] else 0) for l in parsed_lessons)
            step_total = max(0, p_cnt * 3 - step_skipped)
            pct = round(step_done / step_total * 100) if step_total else (100 if p_cnt and step_skipped else 0)
            u_obj['stats'] = {
                'totalLessons': len(u_obj['lessons']),
                'parsedLessons': p_cnt,
                'isParsed': p_cnt > 0,
                'startedLessons': started_cnt,
                'masteredLessons': mastered_cnt,
                'stepDone': step_done,
                'stepTotal': step_total,
                'percent': pct,
            }

        total_units = len(units)
        parsed_units = sum(1 for u in units if u['stats']['isParsed'])
        started_units = sum(1 for u in units if u['stats']['startedLessons'] > 0)
        completed_units = sum(1 for u in units if u['stats']['isParsed'] and u['stats']['percent'] >= 100)
        total_parsed_lessons = sum(u['stats']['parsedLessons'] for u in units)
        started_lessons = sum(u['stats']['startedLessons'] for u in units)
        mastered_lessons = sum(u['stats']['masteredLessons'] for u in units)
        all_step_done = sum(u['stats']['stepDone'] for u in units)
        all_step_total = sum(u['stats']['stepTotal'] for u in units)
        parsed_pct = round(all_step_done / all_step_total * 100) if all_step_total else 0
        overall_pct = round(sum(u['stats']['percent'] for u in units) / total_units) if total_units else 0

        cur_idx = 0
        for i, u in enumerate(units):
            if u['stats']['startedLessons'] > 0:
                cur_idx = i
        if total_units and units[cur_idx]['stats']['startedLessons'] == 0:
            for i, u in enumerate(units):
                if u['stats']['isParsed']:
                    cur_idx = i
                    break

        cur_unit_data = None
        if units:
            cu = units[cur_idx]
            cur_unit_data = {
                'index': cur_idx + 1,
                'name': cu['name'],
                'stats': cu['stats'],
                'lessons': [
                    {
                        'name': l['name'],
                        'page': l['page'],
                        'parsed': l['parsed'],
                        'steps': l['progress']['steps'] if l['progress'] else {
                            'preview': _parse_step(''),
                            'learn': _parse_step(''),
                            'drill': _parse_step(''),
                        },
                        'doneSteps': l['progress']['doneSteps'] if l['progress'] else 0,
                        'started': l['progress']['started'] if l['progress'] else False,
                        'mastered': l['progress']['mastered'] if l['progress'] else False,
                        'tier': l['progress']['tier'] if l['progress'] else '',
                        'lastDate': l['progress']['lastDate'] if l['progress'] else '',
                    }
                    for l in cu['lessons'] if l['parsed']
                ],
            }

        status_lines = []
        sm = re.search(r'^##\s+三、解析状态\s*$(.*)', raw, re.M | re.S)
        if sm:
            for ln in sm.group(1).splitlines():
                if ln.strip().startswith('- '):
                    status_lines.append(ln.strip()[2:].strip())
        out.append({
            'title': title,
            'file': fn,
            'rel': '档案/课本结构/' + fn,
            'units': units,
            'summary': {
                'totalUnits': total_units,
                'parsedUnits': parsed_units,
                'startedUnits': started_units,
                'completedUnits': completed_units,
                'totalParsedLessons': total_parsed_lessons,
                'startedLessons': started_lessons,
                'masteredLessons': mastered_lessons,
                'stepDone': all_step_done,
                'stepTotal': all_step_total,
                'parsedPercent': parsed_pct,
                'overallPercent': overall_pct,
                'currentUnitIndex': cur_idx + 1 if total_units else 0,
                'currentUnit': cur_unit_data,
            },
            'status': status_lines,
        })
    return out


def _infer_card_kind(folder, stem, meta, title):
    if meta.get('kind'):
        return meta['kind']
    combined = stem + ' ' + title
    if '避坑' in combined:
        return '考前个人避坑卡'
    if '总复习' in combined or '复习卡' in combined:
        return '单元总复习卡'
    if '听写' in combined or '默写' in combined:
        return '听写与默写单'
    mapping = dict(OUTPUT_DIRS)
    return mapping.get(folder, folder or '学习产出')


def _kind_bucket(kind, folder):
    if folder == '规划' or '规划' in kind:
        return '规划'
    if folder == '预习卡' or '预习' in kind:
        return '预习卡'
    if folder == '学课记录' or '讲义' in kind or '总复习' in kind:
        return '学课与复习'
    if folder == '实操简报' or '简报' in kind or '辅导' in kind:
        return '辅导简报'
    if folder == '练习记录' or '练习' in kind or '听写' in kind or '默写' in kind:
        return '练习与听写'
    if folder == '试卷分析' or '试卷' in kind or '避坑' in kind:
        return '试卷与避坑'
    return folder or '其他'


def scan_outputs(study_root):
    out_dir = os.path.join(study_root, '产出')
    if not os.path.isdir(out_dir):
        return []
    groups = {}
    for folder in sorted(os.listdir(out_dir)):
        if folder.startswith('.'):
            continue
        fpath = os.path.join(out_dir, folder)
        if not os.path.isdir(fpath):
            continue
        for fn in os.listdir(fpath):
            if fn.startswith('.') or fn.endswith('.aistudy-bak'):
                continue
            full = os.path.join(fpath, fn)
            if not os.path.isfile(full):
                continue
            stem, ext = os.path.splitext(fn)
            ext = ext.lower()
            if ext not in ('.md', '.markdown', '.html', '.htm', '.pdf'):
                continue
            key = (folder, stem)
            g = groups.setdefault(key, {'folder': folder, 'stem': stem, 'files': {}, 'mtime': 0})
            rel = '产出/' + folder + '/' + fn
            st = os.stat(full)
            g['mtime'] = max(g['mtime'], int(st.st_mtime * 1000))
            ftype = 'md' if ext in ('.md', '.markdown') else ('html' if ext in ('.html', '.htm') else 'pdf')
            g['files'][ftype] = {
                'rel': rel,
                'url': '/fs/' + urllib.parse.quote(rel),
                'size': st.st_size,
                'sizeText': human_size(st.st_size),
            }

    results = []
    for (_, stem), g in groups.items():
        folder = g['folder']
        dm = re.match(r'^(\d{4}-\d{2}-\d{2})-(.+)$', stem)
        date_s = dm.group(1) if dm else ''
        rest = dm.group(2) if dm else stem
        subject = ''
        sm = re.match(r'^(数学|语文|英语|物理|化学|生物|历史|地理|道法|政治|科学)-(.+)$', rest)
        if sm:
            subject = sm.group(1)
            short_name = sm.group(2)
        else:
            short_name = rest

        meta, title, summary, highlight, plan_table = {}, short_name, '', '', []
        md_info = g['files'].get('md')
        if md_info:
            raw = _read_utf8(os.path.join(study_root, md_info['rel']))
            meta, body = _strip_frontmatter(raw)
            tm = re.search(r'^#\s+(.+)$', body, re.M)
            if tm:
                title = tm.group(1).strip()
            if meta.get('subtitle'):
                summary = meta['subtitle']
            else:
                for para in body.splitlines():
                    ps = para.strip()
                    if not ps or ps.startswith('#') or ps.startswith('|') or ps.startswith('>') or ps.startswith('!') or ps.startswith(':::') or ps.startswith('- '):
                        continue
                    cleaned = _clean_md_inline(ps)
                    if len(cleaned) >= 8:
                        summary = cleaned[:130]
                        break
            hm = re.search(r'^>\s+(.+)$', body, re.M)
            if hm:
                highlight = _clean_md_inline(hm.group(1))[:140]
            if folder == '规划':
                tbls = _parse_md_tables(body)
                if tbls:
                    plan_table = tbls[0]['rows']

        kind = _infer_card_kind(folder, stem, meta, title)
        bucket = _kind_bucket(kind, folder)
        results.append({
            'id': hashlib.md5((folder + '/' + stem).encode('utf-8')).hexdigest()[:12],
            'folder': folder,
            'bucket': bucket,
            'kind': kind,
            'stem': stem,
            'date': date_s,
            'subject': subject,
            'title': title,
            'meta': meta.get('meta', ''),
            'summary': summary,
            'highlight': highlight,
            'files': g['files'],
            'hasHtml': 'html' in g['files'],
            'hasPdf': 'pdf' in g['files'],
            'hasMd': 'md' in g['files'],
            'mtime': g['mtime'],
            'planTable': plan_table,
        })
    results.sort(key=lambda x: (x['date'] or '0000-00-00', x['mtime']), reverse=True)
    return results


def scan_originals(study_root):
    orig_dir = os.path.join(study_root, '原件')
    cats = [('课本', '教材与电子课本'), ('试卷', '月考 / 期中 / 期末与单元卷'),
            ('错题', '作业与错题原图'), ('讲题原话', '讲题录音转写与原话')]
    groups = []
    for name, desc in cats:
        sub = os.path.join(orig_dir, name)
        items = []
        if os.path.isdir(sub):
            for fn in sorted(os.listdir(sub)):
                if fn.startswith('.'):
                    continue
                full = os.path.join(sub, fn)
                if not os.path.isfile(full):
                    continue
                ext = os.path.splitext(fn)[1].lower()
                rel = '原件/' + name + '/' + fn
                st = os.stat(full)
                items.append({
                    'name': fn,
                    'rel': rel,
                    'ext': ext.lstrip('.'),
                    'kind': kind_of(ext),
                    'size': st.st_size,
                    'sizeText': human_size(st.st_size),
                    'mtime': int(st.st_mtime * 1000),
                    'url': '/fs/' + urllib.parse.quote(rel),
                })
        groups.append({'name': name, 'desc': desc, 'items': items, 'count': len(items)})
    return groups


# ---------------------------------------------------------------- 请求处理

class Handler(BaseHTTPRequestHandler):
    server_version = 'AIStudyAssistant/1.0'
    protocol_version = 'HTTP/1.1'

    # ---------- 输出 ----------
    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def _bytes(self, payload, ctype):
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(payload)

    def _download(self, payload, filename, ctype='application/octet-stream'):
        quoted = urllib.parse.quote(filename)
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Content-Disposition',
                         "attachment; filename*=UTF-8''" + quoted)
        self.end_headers()
        self.wfile.write(payload)

    def _err(self, msg, code=400):
        self._json({'ok': False, 'error': msg}, code)

    def _body(self):
        try:
            length = int(self.headers.get('Content-Length', 0) or 0)
        except (TypeError, ValueError):
            length = 0
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def log_message(self, fmt, *args):
        pass  # 控制台不刷屏

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        qs = urllib.parse.parse_qs(parsed.query)

        try:
            if path == '/api/health':
                return self._json({'ok': True, 'port': PORT, 'apiVersion': 2,
                                   'root': load_settings()['root'],
                                   'time': time.strftime('%Y-%m-%d %H:%M:%S')})
            if path == '/api/overview':
                return self._json(self.api_overview())
            if path == '/api/roots':
                return self._json(self.api_roots_get())
            if path == '/api/daily':
                return self._json(self.api_daily_get(qs))
            if path == '/api/fs':
                return self._json(self.api_fs(qs))
            if path == '/api/fs/raw':
                return self.api_fs_raw(qs)
            if path == '/api/preview':
                return self._json(self.api_preview(qs))
            if path.startswith('/fs/'):
                return self.serve_fs(path)
            if path == '/api/notes':
                return self._json(self.api_notes_get(qs))
            if path == '/api/sites':
                return self._json(self.api_sites_get())
            if path.startswith('/api/site-cover/'):
                return self.serve_site_cover(path)
            if path == '/api/logs':
                return self._json(self.api_logs(qs))
            if path == '/api/study/dashboard':
                return self._json(self.api_study_dashboard())
            if path == '/api/study/outputs':
                return self._json(self.api_study_outputs())
            if path == '/api/study/map':
                return self._json(self.api_study_map())
            if path == '/api/study/ledger':
                return self._json(self.api_study_ledger())
            if path == '/api/study/originals':
                return self._json(self.api_study_originals())
            if path == '/api/study/skills':
                return self._json(self.api_study_skills())
            if path == '/api/study/skill-doc':
                return self._json(self.api_study_skill_doc(qs))
            if path == '/api/study/tool-file':
                return self.serve_study_tool_file(qs)
            if path.startswith('/tools/'):
                return self.serve_study_tool_asset(path[len('/tools/'):])
        except ValueError as e:
            return self._err(str(e), 400)
        except FileNotFoundError as e:
            return self._err(str(e) or '文件不存在', 404)
        except Exception as e:  # noqa: BLE001 - 本地工具，把异常回给前端好排查
            return self._err('服务端出错：%s' % e, 500)

        return self.serve_static(path)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        try:
            body = self._body()
            if path == '/api/daily':
                return self._json(self.api_daily_save(body))
            if path == '/api/notes/export':
                return self.api_notes_export(body)
            if path == '/api/notes':
                return self._json(self.api_notes_post(body))
            if path == '/api/sites':
                return self._json(self.api_sites_post(body))
            if path == '/api/settings':
                s = save_settings(body)
                append_log('设置根目录', s['root'], '', 'ok')
                return self._json({'ok': True, 'settings': s, 'roots': s['roots']})
            if path == '/api/roots':
                return self._json(self.api_roots_post(body))
            if path == '/api/pick-folder':
                return self._json(self.api_pick_folder())
            if path == '/api/fs/write':
                return self._json(self.api_fs_write(body))
            if path == '/api/fs/op':
                return self._json(self.api_fs_op(body))
            if path == '/api/logs':
                return self._json(self.api_logs_post(body))
            if path == '/api/open':
                return self._json(self.api_open(body))
            if path == '/api/study/lesson-step':
                sr = _study_root()
                res = update_lesson_step(
                    sr,
                    body.get('lesson'),
                    body.get('step'),
                    body.get('status'),
                    subject=body.get('subject') or '数学',
                    page=body.get('page') or '',
                )
                return self._json(res)
        except ValueError as e:
            return self._err(str(e), 400)
        except Exception as e:  # noqa: BLE001
            return self._err('服务端出错：%s' % e, 500)
        return self._err('接口不存在', 404)

    # ---------- 静态文件 ----------
    def serve_static(self, path):
        if path in ('/', ''):
            path = '/index.html'
        full = os.path.abspath(os.path.join(STATIC_DIR, path.lstrip('/')))
        if not full.startswith(STATIC_DIR):
            return self._err('非法路径', 403)
        if not os.path.isfile(full):
            return self._err('页面不存在', 404)
        ctype = mimetypes.guess_type(full)[0] or 'application/octet-stream'
        if ctype.startswith('text/') or ctype in ('application/javascript', 'application/json'):
            ctype += '; charset=utf-8'
        with open(full, 'rb') as f:
            self._bytes(f.read(), ctype)

    def serve_site_cover(self, path):
        """GET /api/site-cover/<文件名> —— 站点封面图，只认 site-covers 里的文件。"""
        name = os.path.basename(urllib.parse.unquote(path[len('/api/site-cover/'):]))
        if not name or name.startswith('.'):
            return self._err('文件名不对', 400)
        full = os.path.join(SITE_COVER_DIR, name)
        if not os.path.isfile(full):
            return self._err('封面不存在', 404)
        ctype = mimetypes.guess_type(full)[0] or 'application/octet-stream'
        with open(full, 'rb') as f:
            self._bytes(f.read(), ctype)

    # ---------- 预览 ----------
    def serve_fs(self, path):
        """GET /fs/<相对路径> —— 把根目录里的文件原样吐出去，支持 Range（音视频拖进度条要用）。"""
        rel = path[len('/fs/'):]
        _, target = safe_join_under_root(rel)
        if not os.path.isfile(target):
            return self._err('文件不存在', 404)
        size = os.path.getsize(target)
        ctype = mimetypes.guess_type(target)[0] or 'application/octet-stream'
        if ctype.startswith('text/') or ctype in ('application/javascript', 'application/json',
                                                  'application/xml', 'image/svg+xml'):
            ctype += '; charset=utf-8'

        range_header = self.headers.get('Range')
        start, end = 0, size - 1
        partial = False
        if range_header:
            m = re.match(r'bytes=(\d*)-(\d*)$', range_header.strip())
            if m:
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                elif m.group(2):
                    start = max(0, size - int(m.group(2)))
                end = min(end, size - 1)
                if start > end or start >= size:
                    self.send_response(416)
                    self.send_header('Content-Range', 'bytes */%d' % size)
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return
                partial = True

        length = end - start + 1
        self.send_response(206 if partial else 200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(length))
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Cache-Control', 'no-store')
        if partial:
            self.send_header('Content-Range', 'bytes %d-%d/%d' % (start, end, size))
        self.end_headers()
        remaining = length
        with open(target, 'rb') as f:
            f.seek(start)
            while remaining > 0:
                chunk = f.read(min(256 * 1024, remaining))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return  # 用户拖进度条会中途断开，正常现象，不当报错
                remaining -= len(chunk)

    def api_preview(self, qs):
        rel = (qs.get('path') or [''])[0]
        _, target = safe_join_under_root(rel)
        if not os.path.isfile(target):
            raise FileNotFoundError('文件不存在')
        name = os.path.basename(target)
        ext = os.path.splitext(name)[1].lower()
        size = os.path.getsize(target)
        kind = kind_of(ext)
        rel_path = rel_to_root(target)
        info = {
            'ok': True, 'path': rel_path, 'name': name, 'ext': ext.lstrip('.'),
            'size': size, 'sizeText': human_size(size),
            'mtime': int(os.path.getmtime(target) * 1000),
            'kind': kind,
            'url': '/fs/' + urllib.parse.quote(rel_path),
        }

        if kind in ('image', 'video', 'audio', 'pdf'):
            return info

        if kind in ('html', 'markdown', 'text'):
            text, truncated = read_text_head(target)
            info['text'] = text
            info['truncated'] = truncated
            info['lines'] = text.count('\n') + 1
            return info

        if kind in ('sheet', 'slide', 'doc'):
            try:
                if kind == 'sheet':
                    info['html'] = sheet_to_html(target, ext)
                elif kind == 'slide':
                    info['html'] = slide_to_html(target)
                else:
                    info['html'] = doc_to_html(target)
            except RuntimeError as e:
                info['kind'] = 'binary'
                info['note'] = str(e)
            except subprocess.TimeoutExpired:
                info['kind'] = 'binary'
                info['note'] = '这份文档太大了，转换超时。用系统里的软件打开更稳。'
            return info

        info['note'] = '这类文件页面里没法直接渲染。'
        return info

    # ---------- 根目录列表 ----------
    def api_roots_get(self):
        s = load_settings()
        roots = []
        for r in s['roots']:
            exists = os.path.isdir(r['path'])
            count = 0
            if exists:
                try:
                    count = len([x for x in os.listdir(r['path']) if not x.startswith('.')])
                except OSError:
                    count = 0
            roots.append({'path': r['path'], 'name': r['name'],
                          'exists': exists, 'count': count,
                          'current': r['path'] == s['root']})
        return {'ok': True, 'roots': roots, 'root': s['root']}

    def api_roots_post(self, body):
        op = body.get('op') or ''
        s = load_settings()
        path = os.path.abspath(os.path.expanduser((body.get('path') or '').strip()))

        if op == 'add':
            if not path or not os.path.isdir(path):
                raise ValueError('这个路径不存在，或者不是文件夹')
            if not any(r['path'] == path for r in s['roots']):
                s['roots'].append({'path': path,
                                   'name': (body.get('name') or '').strip()
                                   or os.path.basename(path) or '根目录'})
            s['root'] = path
            write_json(SETTINGS_FILE, s)
            append_log('添加根目录', path, '', 'ok')
            return {'ok': True, 'roots': self.api_roots_get()['roots'], 'root': s['root']}

        if op == 'remove':
            if len(s['roots']) <= 1:
                raise ValueError('至少留一个根目录')
            s['roots'] = [r for r in s['roots'] if r['path'] != path]
            if s['root'] == path:
                s['root'] = s['roots'][0]['path']
            write_json(SETTINGS_FILE, s)
            append_log('移除根目录', path, '只从列表移除，磁盘文件不动', 'ok')
            return {'ok': True, 'roots': self.api_roots_get()['roots'], 'root': s['root']}

        if op == 'switch':
            if not any(r['path'] == path for r in s['roots']):
                raise ValueError('这个目录不在列表里')
            s['root'] = path
            write_json(SETTINGS_FILE, s)
            return {'ok': True, 'roots': self.api_roots_get()['roots'], 'root': s['root']}

        if op == 'rename':
            name = (body.get('name') or '').strip()
            if not name:
                raise ValueError('名字不能为空')
            for r in s['roots']:
                if r['path'] == path:
                    r['name'] = name
            write_json(SETTINGS_FILE, s)
            return {'ok': True, 'roots': self.api_roots_get()['roots']}

        raise ValueError('未知操作：%s' % op)

    def api_pick_folder(self):
        """弹 macOS 原生选目录窗口，省得手敲路径。"""
        if sys.platform != 'darwin':
            raise ValueError('这个功能只在 macOS 上能用，其它系统直接填路径吧')
        try:
            proc = subprocess.run(
                ['osascript', '-e', 'POSIX path of (choose folder with prompt "选一个文件夹")'],
                capture_output=True, timeout=120)
        except subprocess.TimeoutExpired:
            raise ValueError('选目录超时了')
        if proc.returncode != 0:
            err = (proc.stderr or b'').decode('utf-8', 'replace')
            if 'User canceled' in err or '-128' in err:
                raise ValueError('取消了')
            raise ValueError('选目录窗口打不开：' + (err.strip() or '未知原因'))
        path = (proc.stdout or b'').decode('utf-8', 'replace').strip().rstrip('/')
        if not path or not os.path.isdir(path):
            raise ValueError('没选到有效文件夹')
        return {'ok': True, 'path': path, 'name': os.path.basename(path)}

    # ---------- 写文本文件 ----------
    def api_fs_write(self, body):
        rel = (body.get('path') or '').strip()
        content = body.get('content')
        if not isinstance(content, str):
            raise ValueError('content 必须是字符串')
        if len(content.encode('utf-8')) > MAX_TEXT_WRITE:
            raise ValueError('内容过大（上限 4MB）')
        _, target = safe_join_under_root(rel)
        if not os.path.isfile(target):
            raise FileNotFoundError('文件不存在')
        ext = os.path.splitext(target)[1].lower()
        if ext not in TEXT_EXT:
            raise ValueError('只允许改文本类文件（%s 不行）' % (ext or '无后缀'))
        bak = target + '.aistudy-bak'
        try:
            shutil.copy2(target, bak)
        except OSError:
            bak = None
        with open(target, 'w', encoding='utf-8') as f:
            f.write(content)
        st = os.stat(target)
        append_log('编辑文件', rel_to_root(target),
                   '%d 字' % len(re.sub(r'\s', '', content)))
        return {'ok': True, 'path': rel_to_root(target), 'size': st.st_size,
                'sizeText': human_size(st.st_size), 'mtime': int(st.st_mtime * 1000),
                'backup': os.path.basename(bak) if bak else ''}

    # ---------- 日志清空 ----------
    def api_logs_post(self, body):
        if (body.get('op') or '') == 'clear':
            try:
                open(LOG_FILE, 'w', encoding='utf-8').close()
            except OSError:
                raise ValueError('清不掉，文件可能被占用')
            append_log('清空日志', '', '', 'ok')
            return {'ok': True}
        raise ValueError('未知操作')

    # ---------- 文件操作（新建 / 重命名 / 删除 / 复制） ----------
    def api_fs_op(self, body):
        op = (body.get('op') or '').strip()
        rel = (body.get('path') or '').strip()
        root, target = safe_join_under_root(rel)

        if op == 'mkdir':
            name = (body.get('name') or '').strip()
            if not name:
                raise ValueError('文件夹名不能为空')
            dest = os.path.abspath(os.path.join(target, name))
            if not dest.startswith(root + os.sep):
                raise ValueError('路径不合法')
            if os.path.exists(dest):
                raise ValueError('这个名字已经有了')
            os.makedirs(dest)
            append_log('新建文件夹', rel_to_root(dest), '', 'ok')
            return {'ok': True, 'rel': rel_to_root(dest)}

        if op == 'newfile':
            name = (body.get('name') or '').strip()
            if not name:
                raise ValueError('文件名不能为空')
            if not os.path.isdir(target):
                raise ValueError('目标不是文件夹')
            dest = os.path.abspath(os.path.join(target, name))
            if not dest.startswith(root + os.sep):
                raise ValueError('路径不合法')
            if os.path.exists(dest):
                raise ValueError('这个名字已经有了')
            with open(dest, 'w', encoding='utf-8') as f:
                f.write(body.get('content') or '')
            append_log('新建文件', rel_to_root(dest), '', 'ok')
            return {'ok': True, 'rel': rel_to_root(dest),
                    'name': os.path.basename(dest)}

        if op == 'rename':
            name = (body.get('name') or '').strip()
            if not name:
                raise ValueError('新名字不能为空')
            if not os.path.exists(target):
                raise FileNotFoundError('这个文件不在了')
            if target == root:
                raise ValueError('根目录不能改名')
            dest = os.path.abspath(os.path.join(os.path.dirname(target), name))
            if not dest.startswith(root + os.sep):
                raise ValueError('路径不合法')
            if os.path.exists(dest) and os.path.abspath(dest) != os.path.abspath(target):
                raise ValueError('这个名字已经有了')
            os.rename(target, dest)
            append_log('重命名', rel_to_root(target) + ' → ' + name, '', 'ok')
            return {'ok': True, 'rel': rel_to_root(dest), 'name': name}

        if op == 'delete':
            if not os.path.exists(target):
                raise FileNotFoundError('这个文件不在了')
            if target == root:
                raise ValueError('根目录不能删')
            trash = os.path.join(DATA_DIR, '.trash')
            os.makedirs(trash, exist_ok=True)
            stamp = time.strftime('%Y%m%d-%H%M%S')
            dest = os.path.join(trash, '%s__%s' % (stamp, os.path.basename(target)))
            i = 2
            while os.path.exists(dest):
                dest = os.path.join(trash, '%s-%d__%s' % (stamp, i, os.path.basename(target)))
                i += 1
            shutil.move(target, dest)
            append_log('删除', rel_to_root(target), '已移到 data/.trash，能手动捡回来', 'ok')
            return {'ok': True, 'trashed': os.path.basename(dest)}

        if op == 'duplicate':
            if not os.path.exists(target):
                raise FileNotFoundError('这个文件不在了')
            folder = os.path.dirname(target)
            stem, ext = os.path.splitext(os.path.basename(target))
            dest = os.path.join(folder, '%s 副本%s' % (stem, ext))
            i = 2
            while os.path.exists(dest):
                dest = os.path.join(folder, '%s 副本 %d%s' % (stem, i, ext))
                i += 1
            if os.path.isdir(target):
                shutil.copytree(target, dest)
            else:
                shutil.copy2(target, dest)
            append_log('复制一份', rel_to_root(dest), '', 'ok')
            return {'ok': True, 'rel': rel_to_root(dest)}

        raise ValueError('未知操作：%s' % op)

    # ---------- 首页概览 ----------
    def api_overview(self):
        notes, _ = load_notes_state()
        sites = load_sites()
        daily = load_daily()
        t = today_str()
        today_content = (daily.get('days', {}).get(t) or {}).get('content', '')
        logs = read_logs()
        today_logs = [l for l in logs if (l.get('time') or '').startswith(t)]
        return {
            'ok': True,
            'date': t,
            'weekday': '星期' + '一二三四五六日'[time.localtime().tm_wday],
            'stats': {
                'notes': len(notes),
                'sites': len(sites.get('items', [])),
                'todayChars': len(re.sub(r'\s', '', today_content)),
                'todayLogs': len(today_logs),
                'noteChars': sum(n.get('chars') or 0 for n in notes),
            },
            'recentNotes': [note_summary(n) for n in notes[:5]],
            'recentLogs': logs[:6],
            'root': load_settings()['root'],
        }

    # ---------- 每日记录 ----------
    def api_daily_get(self, qs):
        daily = load_daily()
        days = daily.get('days', {})
        date = (qs.get('date') or [today_str()])[0]
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', date or ''):
            raise ValueError('日期格式不对')
        day = days.get(date) or {}
        return {
            'ok': True,
            'date': date,
            'content': day.get('content', ''),
            'updatedAt': day.get('updatedAt', 0),
            'dates': sorted(days.keys(), reverse=True)[:60],
        }

    def api_daily_save(self, body):
        date = body.get('date') or today_str()
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', date):
            raise ValueError('日期格式不对')

        if (body.get('op') or '') == 'delete':
            daily = load_daily()
            days = daily.get('days', {})
            if date in days:
                days.pop(date, None)
                save_daily(daily)
                append_log('删除每日记录', date, '这一天的正文已清掉', 'ok')
            return {'ok': True, 'date': date, 'deleted': True}

        content = body.get('content')
        if not isinstance(content, str):
            raise ValueError('content 必须是字符串')
        if len(content) > MAX_NOTE_SIZE:
            raise ValueError('内容过大')
        daily = load_daily()
        days = daily.setdefault('days', {})
        prev = days.get(date) or {}
        days[date] = {'content': content, 'updatedAt': now_ms(),
                      'createdAt': prev.get('createdAt') or now_ms()}
        save_daily(daily)
        n_chars = len(re.sub(r'\s', '', content))
        append_log('保存每日记录', date, '%d 字' % n_chars)
        return {'ok': True, 'date': date, 'updatedAt': days[date]['updatedAt'],
                'chars': n_chars}

    # ---------- 本地文件 ----------
    def api_fs(self, qs):
        op = (qs.get('op') or ['list'])[0]
        rel = (qs.get('path') or [''])[0]

        if op == 'search':
            q = (qs.get('q') or [''])[0].strip().lower()
            root = load_settings()['root']
            if not q:
                return {'ok': True, 'results': [], 'q': ''}
            skip_dirs = {'node_modules', '__pycache__', '.git', '.cache', '.Trash',
                         'Library', 'venv', '.venv', 'dist', 'build'}
            results = []
            base_depth = root.rstrip(os.sep).count(os.sep)
            for dirpath, dirnames, filenames in os.walk(root):
                depth = dirpath.rstrip(os.sep).count(os.sep) - base_depth
                if depth >= 6:
                    dirnames[:] = []
                dirnames[:] = [d for d in dirnames
                               if not d.startswith('.') and d not in skip_dirs]
                for fn in filenames:
                    if fn.startswith('.'):
                        continue
                    if q not in fn.lower():
                        continue
                    full = os.path.join(dirpath, fn)
                    try:
                        st = os.stat(full)
                    except OSError:
                        continue
                    ext = os.path.splitext(fn)[1].lower()
                    results.append({
                        'name': fn, 'rel': rel_to_root(full),
                        'size': st.st_size, 'sizeText': human_size(st.st_size),
                        'mtime': int(st.st_mtime * 1000), 'ext': ext,
                        'kind': kind_of(ext),
                        'folder': rel_to_root(dirpath) or '/',
                    })
                    if len(results) >= MAX_SEARCH_HITS:
                        break
                if len(results) >= MAX_SEARCH_HITS:
                    break
            results.sort(key=lambda r: -(r['mtime'] or 0))
            return {'ok': True, 'results': results, 'q': q, 'capped': len(results) >= MAX_SEARCH_HITS}

        root, target = safe_join_under_root(rel)

        if op == 'tree':
            if not os.path.isdir(target):
                raise FileNotFoundError('目录不存在')
            children = []
            try:
                names = sorted(os.listdir(target), key=lambda n: (not os.path.isdir(os.path.join(target, n)), n.lower()))
            except PermissionError:
                raise ValueError('没有权限读这个目录')
            for name in names:
                if name.startswith('.'):
                    continue
                p = os.path.join(target, name)
                is_dir = os.path.isdir(p)
                ext = '' if is_dir else os.path.splitext(name)[1].lower()
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                children.append({
                    'name': name, 'rel': rel_to_root(p), 'dir': is_dir,
                    'ext': ext, 'kind': 'dir' if is_dir else kind_of(ext),
                    'sizeText': '文件夹' if is_dir else human_size(st.st_size),
                    'mtime': int(st.st_mtime * 1000),
                })
            return {'ok': True, 'path': rel_to_root(target), 'children': children}

        if op == 'read':
            if not os.path.isfile(target):
                raise FileNotFoundError('文件不存在')
            name = os.path.basename(target)
            ext = os.path.splitext(name)[1].lower()
            size = os.path.getsize(target)
            mtime = int(os.path.getmtime(target) * 1000)
            info = {'ok': True, 'path': rel_to_root(target), 'name': name, 'size': size,
                    'sizeText': human_size(size), 'mtime': mtime, 'ext': ext,
                    'isImage': ext in IMAGE_EXT, 'text': None, 'truncated': False}
            if ext in IMAGE_EXT:
                info['rawUrl'] = '/api/fs/raw?path=' + urllib.parse.quote(rel_to_root(target))
                return info
            if ext in TEXT_EXT or size < 4096:
                try:
                    with open(target, 'r', encoding='utf-8', errors='replace') as f:
                        text = f.read(MAX_TEXT_PREVIEW + 1)
                except OSError:
                    text = ''
                if len(text) > MAX_TEXT_PREVIEW:
                    text = text[:MAX_TEXT_PREVIEW]
                    info['truncated'] = True
                info['text'] = text
            return info

        # list
        if not os.path.isdir(target):
            raise FileNotFoundError('目录不存在')
        entries = []
        try:
            names = os.listdir(target)
        except PermissionError:
            raise ValueError('没有权限读取这个目录')
        for name in names:
            if name.startswith('.'):
                continue
            p = os.path.join(target, name)
            try:
                st = os.stat(p)
            except OSError:
                continue
            is_dir = os.path.isdir(p)
            entry_ext = '' if is_dir else os.path.splitext(name)[1].lower()
            entries.append({
                'name': name,
                'rel': rel_to_root(p),
                'dir': is_dir,
                'size': 0 if is_dir else st.st_size,
                'sizeText': '文件夹' if is_dir else human_size(st.st_size),
                'mtime': int(st.st_mtime * 1000),
                'ext': entry_ext,
                'kind': 'dir' if is_dir else kind_of(entry_ext),
            })
        entries.sort(key=lambda e: (not e['dir'], e['name'].lower()))
        parent_rel = rel_to_root(os.path.dirname(target)) if target != root else None
        return {'ok': True, 'root': root, 'path': rel_to_root(target), 'parent': parent_rel,
                'entries': entries}

    def api_fs_raw(self, qs):
        rel = (qs.get('path') or [''])[0]
        _, target = safe_join_under_root(rel)
        if not os.path.isfile(target):
            return self._err('文件不存在', 404)
        ext = os.path.splitext(target)[1].lower()
        if ext not in IMAGE_EXT:
            return self._err('只允许预览图片', 403)
        ctype = mimetypes.guess_type(target)[0] or 'application/octet-stream'
        with open(target, 'rb') as f:
            self._bytes(f.read(), ctype)

    # ---------- 笔记本 ----------
    def api_notes_get(self, qs):
        if (qs.get('trash') or [''])[0]:
            trashed = []
            for n in list_notes(TRASH_DIR):
                s = note_summary(n)
                s['deletedAt'] = n.get('updatedAt') or 0
                trashed.append(s)
            return {'ok': True, 'notes': trashed, 'categories': []}

        notes, cats = load_notes_state()
        note_id = (qs.get('id') or [''])[0]
        if note_id:
            n = find_note(note_id)
            if not n:
                raise FileNotFoundError('笔记不存在')
            n.pop('_abs', None)
            return {'ok': True, 'note': n}
        ordered = sorted(notes, key=lambda b: (0 if b.get('pinned') else 1,
                                               -(b.get('updatedAt') or 0)))
        return {'ok': True, 'notes': [note_summary(n) for n in ordered], 'categories': cats,
                'colors': NOTE_COLORS}

    def api_notes_export(self, body):
        ids = body.get('ids') or []
        if not isinstance(ids, list) or not ids:
            raise ValueError('没有选中笔记')
        buf = io.BytesIO()
        used = set()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
            for nid in ids:
                n = find_note(str(nid))
                if not n:
                    continue
                base = _safe_filename(n.get('title') or '未命名笔记')
                name = base + '.md'
                i = 2
                while name in used:
                    name = '%s (%d).md' % (base, i)
                    i += 1
                used.add(name)
                zf.writestr(name, n.get('content') or '')
        data = buf.getvalue()
        append_log('批量导出笔记', '%d 篇' % len(used), '', 'ok')
        self._download(data, '笔记导出-%s.zip' % time.strftime('%Y%m%d-%H%M'), 'application/zip')

    def api_notes_post(self, body):
        op = body.get('op') or ''

        if op == 'cats':
            cats = body.get('categories')
            if not isinstance(cats, list):
                raise ValueError('categories 必须是数组')
            return {'ok': True, 'categories': save_note_cats(cats)}

        if op == 'create':
            title = (body.get('title') or '未命名笔记').strip() or '未命名笔记'
            note_id = 'nb_' + uuid.uuid4().hex[:10]
            path = unique_note_path(title, note_id)
            note = {
                'id': note_id, 'title': title,
                'category': (body.get('category') or '').strip(),
                'color': body.get('color') if body.get('color') in NOTE_COLORS else 'navy',
                'createdAt': now_ms(), 'updatedAt': now_ms(),
                'content': body.get('content') or '', '_abs': path,
            }
            write_note_file(note)
            append_log('新建笔记', title, '', 'ok')
            return {'ok': True, 'note': note_summary(note)}

        if op == 'update':
            note_id = body.get('id') or ''
            n = find_note(note_id)
            if not n:
                raise FileNotFoundError('笔记不存在')
            old_path = n['_abs']
            title = (body.get('title') or n.get('title') or '未命名笔记').strip() or '未命名笔记'
            content = body.get('content')
            if content is not None and not isinstance(content, str):
                raise ValueError('content 必须是字符串')
            if content is not None and len(content) > MAX_NOTE_SIZE:
                raise ValueError('内容过大')
            new_path = unique_note_path(title, note_id, exclude=old_path)
            n['title'] = title
            n['category'] = (body.get('category') if body.get('category') is not None
                             else n.get('category') or '').strip()
            if body.get('color') in NOTE_COLORS:
                n['color'] = body['color']
            if body.get('pinned') is not None:
                n['pinned'] = 1 if body['pinned'] else 0
            if content is not None:
                n['content'] = content
            n['updatedAt'] = now_ms()
            n['_abs'] = new_path
            write_note_file(n)
            if os.path.abspath(new_path) != os.path.abspath(old_path) and os.path.exists(old_path):
                try:
                    os.remove(old_path)
                except OSError:
                    pass
            append_log('保存笔记', title, '%d 字' % len(re.sub(r'\s', '', n.get('content') or '')))
            return {'ok': True, 'note': note_summary(n)}

        if op == 'delete':
            note_id = body.get('id') or ''
            n = find_note(note_id)
            if not n:
                raise FileNotFoundError('笔记不存在')
            dest = os.path.join(TRASH_DIR, os.path.basename(n['_abs']))
            if os.path.exists(dest):
                stem, ext = os.path.splitext(dest)
                dest = '%s-%d%s' % (stem, now_ms(), ext)
            shutil.move(n['_abs'], dest)
            append_log('删除笔记', n.get('title') or note_id, '移入回收站', 'ok')
            return {'ok': True, 'id': note_id}

        if op == 'restore':
            note_id = body.get('id') or ''
            n = find_note(note_id, TRASH_DIR)
            if not n:
                raise FileNotFoundError('回收站里没有这条笔记')
            dest = unique_note_path(n.get('title') or '未命名笔记', note_id)
            shutil.move(n['_abs'], dest)
            n['updatedAt'] = now_ms()
            n['_abs'] = dest
            write_note_file(n)
            append_log('恢复笔记', n.get('title') or note_id, '', 'ok')
            return {'ok': True, 'note': note_summary(n)}

        if op == 'purge':
            note_id = body.get('id') or ''
            n = find_note(note_id, TRASH_DIR)
            if not n:
                raise FileNotFoundError('回收站里没有这条笔记')
            os.remove(n['_abs'])
            append_log('彻底删除笔记', n.get('title') or note_id, '不可恢复', 'ok')
            return {'ok': True, 'id': note_id}

        if op == 'purge_all':
            n = 0
            for item in list_notes(TRASH_DIR):
                try:
                    os.remove(item['_abs'])
                    n += 1
                except OSError:
                    pass
            append_log('清空回收站', '', '%d 篇' % n, 'ok')
            return {'ok': True, 'purged': n}

        raise ValueError('未知操作：%s' % op)

    # ---------- 站点 ----------
    def api_sites_get(self):
        data = load_sites()
        items = sorted(data['items'], key=lambda x: (x.get('order', 0), -(x.get('createdAt') or 0)))
        return {'ok': True, 'sites': items, 'cats': data['cats'], 'colors': NOTE_COLORS}

    def api_sites_post(self, body):
        op = body.get('op') or ''
        data = load_sites()

        if op == 'save':
            name = (body.get('name') or '').strip()
            url = (body.get('url') or '').strip()
            if not name:
                raise ValueError('名称不能为空')
            if url and not re.match(r'^https?://', url, re.I):
                url = 'https://' + url
            site_id = body.get('id') or ''
            color = body.get('color') if body.get('color') in NOTE_COLORS else 'navy'
            cat = (body.get('cat') or '').strip()
            note = (body.get('note') or '').strip()
            cover_in = body.get('cover') or ''
            cover_cleared = bool(body.get('coverCleared'))
            if site_id:
                hit = next((s for s in data['items'] if s.get('id') == site_id), None)
                if not hit:
                    raise FileNotFoundError('站点不存在')
                hit.update({'name': name, 'url': url, 'cat': cat, 'color': color,
                            'note': note, 'updatedAt': now_ms()})
                if cover_in:
                    old = hit.get('cover') or ''
                    hit['cover'] = save_cover_dataurl(site_id, cover_in)
                    if old and old != hit['cover']:
                        drop_cover(old)
                elif cover_cleared:
                    drop_cover(hit.get('cover'))
                    hit['cover'] = ''
                saved = hit
                append_log('编辑站点', name, url)
            else:
                new_id = 'isf_' + uuid.uuid4().hex[:10]
                saved = {'id': new_id, 'name': name, 'url': url,
                         'cat': cat, 'color': color, 'note': note, 'cover': '',
                         'createdAt': now_ms(), 'updatedAt': now_ms(),
                         'order': len(data['items'])}
                if cover_in:
                    saved['cover'] = save_cover_dataurl(new_id, cover_in)
                data['items'].append(saved)
                append_log('新建站点', name, url)
            if cat and cat not in data['cats']:
                data['cats'].append(cat)
            save_sites(data)
            return {'ok': True, 'site': saved, 'cats': data['cats']}

        if op == 'delete':
            site_id = body.get('id') or ''
            hit = next((s for s in data['items'] if s.get('id') == site_id), None)
            if not hit:
                raise FileNotFoundError('站点不存在')
            data['items'] = [s for s in data['items'] if s.get('id') != site_id]
            drop_cover(hit.get('cover'))
            save_sites(data)
            append_log('删除站点', hit.get('name') or site_id, hit.get('url') or '')
            return {'ok': True, 'id': site_id}

        if op == 'cats':
            cats = body.get('categories')
            if not isinstance(cats, list):
                raise ValueError('categories 必须是数组')
            cats = [c.strip() for c in cats if isinstance(c, str) and c.strip()]
            keep = set(cats)
            for s in data['items']:
                if s.get('cat') and s['cat'] not in keep:
                    s['cat'] = ''
            data['cats'] = cats
            save_sites(data)
            append_log('调整站点分类', '、'.join(cats) or '（清空）', '', 'ok')
            return {'ok': True, 'cats': cats, 'sites': data['items']}

        if op == 'cat_rename':
            old = (body.get('from') or '').strip()
            new = (body.get('to') or '').strip()
            if not old or not new:
                raise ValueError('旧名和新名都要有')
            if new in data['cats'] and new != old:
                raise ValueError('已经有同名分类了')
            data['cats'] = [new if c == old else c for c in data['cats']]
            if old not in data['cats'] and old not in [new]:
                pass
            for s in data['items']:
                if s.get('cat') == old:
                    s['cat'] = new
            save_sites(data)
            append_log('分类改名', '%s → %s' % (old, new), '', 'ok')
            return {'ok': True, 'cats': data['cats'], 'sites': data['items']}

        if op == 'cat_delete':
            name = (body.get('name') or '').strip()
            if not name:
                raise ValueError('缺分类名')
            data['cats'] = [c for c in data['cats'] if c != name]
            n = 0
            for s in data['items']:
                if s.get('cat') == name:
                    s['cat'] = ''
                    n += 1
            save_sites(data)
            append_log('删除站点分类', name, '%d 个站点回到未分类' % n, 'ok')
            return {'ok': True, 'cats': data['cats'], 'sites': data['items'], 'moved': n}

        raise ValueError('未知操作：%s' % op)

    # ---------- 日志 ----------
    def api_logs(self, qs):
        items = read_logs()
        q = (qs.get('q') or [''])[0].strip().lower()
        action = (qs.get('action') or [''])[0].strip()
        since = (qs.get('since') or [''])[0].strip()
        limit = 200
        try:
            limit = min(1000, max(1, int((qs.get('limit') or ['200'])[0])))
        except ValueError:
            limit = 200
        if since:
            items = [i for i in items if (i.get('time') or '')[:10] >= since]
        if action:
            items = [i for i in items if i.get('action') == action]
        if q:
            items = [i for i in items if q in json.dumps(i, ensure_ascii=False).lower()]
        actions = []
        for i in read_logs():
            a = i.get('action')
            if a and a not in actions:
                actions.append(a)
        return {'ok': True, 'logs': items[:limit], 'total': len(items),
                'actions': actions, 'allTotal': len(read_logs())}

    # ---------- 打开访达 / 用默认程序打开 ----------
    def api_open(self, body):
        rel = (body.get('path') or '').strip()
        mode = (body.get('mode') or 'reveal').strip()
        _, target = safe_join_under_root(rel)
        if not os.path.exists(target):
            raise FileNotFoundError('路径不存在')
        if sys.platform == 'darwin':
            if mode == 'app' and os.path.isfile(target):
                subprocess.Popen(['open', target])
                action = '用默认程序打开'
            elif os.path.isfile(target):
                subprocess.Popen(['open', '-R', target])
                action = '打开所在位置'
            else:
                subprocess.Popen(['open', target])
                action = '打开文件夹'
        elif sys.platform.startswith('win'):
            subprocess.Popen(['explorer', os.path.normpath(target)])
            action = '打开资源管理器'
        else:
            subprocess.Popen(['xdg-open', target if os.path.isdir(target) else os.path.dirname(target)])
            action = '打开文件夹'
        append_log(action, rel_to_root(target) or '/', '', 'ok')
        return {'ok': True}

    # ---------- shiyuanskill 学习成果聚合接口（只读） ----------
    def api_study_dashboard(self):
        sr = _study_root()
        student = parse_student(sr)
        progress = parse_progress(sr)
        textbooks = parse_textbooks(sr, progress)
        mastery = parse_mastery(sr)
        ledger = parse_ledger(sr)
        outputs = scan_outputs(sr)
        checklist = parse_checklist(sr)
        originals = scan_originals(sr)

        progress_summary = [
            {
                'title': tb['title'],
                'summary': tb['summary'],
                'units': [
                    {
                        'name': u['name'],
                        'isParsed': u['stats']['isParsed'],
                        'percent': u['stats']['percent'],
                        'startedLessons': u['stats']['startedLessons'],
                        'parsedLessons': u['stats']['parsedLessons'],
                        'masteredLessons': u['stats']['masteredLessons'],
                        'stepDone': u['stats']['stepDone'],
                        'stepTotal': u['stats']['stepTotal'],
                    }
                    for u in tb['units']
                ],
            }
            for tb in textbooks
        ]

        plans = [o for o in outputs if o['bucket'] == '规划']
        latest_plan = plans[0] if plans else None
        diagnoses = [o for o in outputs if o['bucket'] == '诊断报告']
        handcards = [o for o in outputs if o['bucket'] == '辅导手卡']

        reviews = []
        seen_topics = []
        for it in ledger['items']:
            if it['dueStatus'] in ('overdue', 'today', 'soon'):
                title = it['topic'] or it['question']
                seen_topics.append(re.sub(r'[（(].*?[）)]', '', title).strip())
                reviews.append({
                    'source': 'ledger', 'id': it['id'], 'title': title,
                    'sub': it['stuckPoint'] or it['status'], 'date': it['nextReview'],
                    'dueStatus': it['dueStatus'], 'dueDays': it['dueDays'],
                    'briefPath': it.get('briefPath', ''),
                })
        for it in mastery['items']:
            if it['dueStatus'] in ('overdue', 'today', 'soon'):
                clean_t = re.sub(r'[（(].*?[）)]', '', it['topic'] or '').strip()
                # 若台账中已有高度重合的知识点，合并去重，避免首页重复提醒
                dup = any(
                    clean_t and st and (clean_t in st or st in clean_t or (len(clean_t) >= 4 and clean_t[:4] in st))
                    for st in seen_topics
                )
                if dup:
                    continue
                reviews.append({
                    'source': 'mastery', 'id': '', 'title': it['topic'],
                    'sub': '当前掌握：' + (it['tier'] or '—'), 'date': it['nextReview'],
                    'dueStatus': it['dueStatus'], 'dueDays': it['dueDays'],
                    'briefPath': '',
                })
        reviews.sort(key=lambda x: (x['dueDays'] if x['dueDays'] is not None else 999))

        t = today_str()
        return {
            'ok': True,
            'date': t,
            'weekday': '星期' + '一二三四五六日'[time.localtime().tm_wday],
            'studyRoot': sr,
            'student': student,
            'progressSummary': progress_summary,
            'latestPlan': latest_plan,
            'diagnoses': diagnoses[:8],
            'handcards': handcards[:8],
            'reviewsDue': reviews,
            'mastery': mastery,
            'ledgerStats': ledger['stats'],
            'recentOutputs': outputs[:8],
            'checklist': checklist,
            'counts': {
                'outputs': len(outputs),
                'masteredTopics': mastery['counts'].get('会变', 0) + mastery['counts'].get('讲得出', 0),
                'totalTopics': mastery['total'],
                'pendingLedger': ledger['stats']['pending'],
                'dueReviews': len(reviews),
                'originals': sum(g['count'] for g in originals),
            },
        }

    def api_study_outputs(self):
        sr = _study_root()
        outputs = scan_outputs(sr)
        buckets = []
        for o in outputs:
            if o['bucket'] not in buckets:
                buckets.append(o['bucket'])
        subjects = []
        for o in outputs:
            if o['subject'] and o['subject'] not in subjects:
                subjects.append(o['subject'])
        return {'ok': True, 'outputs': outputs, 'buckets': buckets, 'subjects': subjects}

    def api_study_map(self):
        sr = _study_root()
        progress = parse_progress(sr)
        textbooks = parse_textbooks(sr, progress)
        mastery = parse_mastery(sr)
        checklist = parse_checklist(sr)
        student = parse_student(sr)
        scores = parse_test_scores(sr)
        return {'ok': True, 'textbooks': textbooks, 'progress': progress,
                'mastery': mastery, 'checklist': checklist, 'student': student, 'scores': scores}

    def api_study_ledger(self):
        sr = _study_root()
        return {'ok': True, **parse_ledger(sr)}

    def api_study_originals(self):
        sr = _study_root()
        return {'ok': True, 'groups': scan_originals(sr)}

    def _skills_base(self):
        cands = []
        if _IS_EMBEDDED_SKILL:
            cands.append(os.path.dirname(os.path.dirname(BASE)))
        cands.extend([
            os.path.join(BASE, 'shiyuanskill', 'skills'),
            os.path.join(os.path.dirname(BASE), 'shiyuanskill', 'skills'),
        ])
        for cand in cands:
            if os.path.isdir(cand):
                return os.path.realpath(cand)
        return ''

    def api_study_skills(self):
        sbase = self._skills_base()
        ver_info = {'version': '', 'updated_at': '', 'summary': ''}
        if sbase:
            ver_path = os.path.join(sbase, 'shiyuanskill', 'version.json')
            if os.path.isfile(ver_path):
                try:
                    ver_info = json.loads(_read_utf8(ver_path) or '{}')
                except Exception:
                    pass

        def make_item(title, desc, rel, cmd, is_diag=False, tag='', steps=None):
            exists = bool(sbase and os.path.isfile(os.path.join(sbase, rel)))
            return {
                'title': title,
                'desc': desc,
                'rel': rel,
                'cmd': cmd,
                'isDiagnosis': is_diag,
                'tag': tag or ('诊断' if is_diag else ''),
                'steps': steps or [],
                'exists': exists,
            }

        groups = [
            {
                'id': 'diagnosis',
                'name': '诊断与学情评估',
                'sub': '先靠真实做题证据看清哪些已经掌握、哪些还没掌握',
                'items': [
                    make_item('学情全面诊断', '老档案汇总、拆旧卷或 5 题统一体检，出简洁零重复诊断报告（白底 HTML）',
                              'shiyuanskill/references/diagnose.md',
                              '$shiyuanskill 帮我做一次全面学情诊断，查清哪些已经掌握、哪些还没掌握', True, '', ['step1']),
                    make_item('试卷分析', '逐题拆解整张考试卷，找出核心错因与先练哪 1 到 2 项',
                              'shiyuanskill/references/exam.md',
                              '$shiyuanskill 帮我分析这张考试卷，找出最先需要解决的问题', True, '', ['step1']),
                    make_item('日常作业核对', '拍一页写完的作业出极简表格核对，糊字先确认，空白作业拒给答案',
                              'shiyuanskill/references/homework.md',
                              '$shiyuanskill 帮我核对一下这页刚写完的作业，挑最值得弄懂的 1 到 2 道题', True, '', ['step1']),
                    make_item('单元摸底自测', '没有错题记录时出 5 道梯度题一测建档，快速定位薄弱点',
                              'shiyuanskill/references/drill.md',
                              '$shiyuanskill 帮我出 5 道单元摸底题，测一下这一单元的掌握情况', True, '', ['step1']),
                    make_item('陪同者校验', '1 分钟 4 行客观实况卡，说清学习者独立做对了什么、接下来陪同者优先配合练哪 1 件事',
                              'shiyuanskill/references/case-schema.md',
                              '$shiyuanskill 我是陪同者，帮我校验一下学习者今天或这周实际学得怎么样，接下来优先配合练哪一件事？', True, '', ['step1', 'step5']),
                    make_item('考前避坑', '把平时反复做错的地方浓缩成 1 页 A4 动笔前自查清单',
                              'shiyuanskill/references/case-schema.md',
                              '$shiyuanskill 把学习者平时反复做错的地方整理成一页考前避坑自查卡', True, '', ['step1', 'step5']),
                ],
            },
            {
                'id': 'learning',
                'name': '辅导与日常学习',
                'sub': '针对诊断出的薄弱点，学习者和陪同者互相配合一步步学明白、练扎实',
                'items': [
                    make_item('错题辅导手卡', '学习者走五步引导；需要配合时直接拿带原题底牌的白底 HTML 辅导手卡',
                              'shiyuanskill/references/tutor.md',
                              '$shiyuanskill 这道题没弄懂，请给我一份错题辅导手卡，方便学习者和陪同者互相配合', True, '', ['step3']),
                    make_item('课前预习卡', '拍课本这一节，出不翻书也能自己读懂的双面 A4 预习学案',
                              'shiyuanskill/references/preview.md',
                              '$shiyuanskill 明天要学这一节，帮我做一张不翻课本也能看懂的课前预习卡', False, '', ['step2']),
                    make_item('课程学习与单元复习', '七步讲透一节新课（含四象限与渐隐题），或结合历史错题出整章总复习卡',
                              'shiyuanskill/references/learn.md',
                              '$shiyuanskill 这节课没听懂，请结合示范和讲义帮我把这一课讲透', False, '', ['step2']),
                    make_item('巩固练习卷', '按历史错题出同类变式卷，带「确定会 / 不确定」标记，网页做完可一键回传',
                              'shiyuanskill/references/drill.md',
                              '$shiyuanskill 按之前做错的地方，帮我出一份巩固练习卷', False, '', ['step4']),
                    make_item('记忆抽背与听写', '英语词句、古诗文、政史地生遮盖快抽与间隔复测，支持对折听写单',
                              'shiyuanskill/references/memory-recall.md',
                              '$shiyuanskill 帮我抽背这组单词或古诗，并出一张可以打印的对折听写单', True, '', ['step4']),
                    make_item('阅读理解与作文改稿', '阅读带回原文找依据；作文先夸具体原句再只改关键一段，绝不代写',
                              'shiyuanskill/references/reading-writing.md',
                              '$shiyuanskill 帮我看看这篇阅读理解或作文初稿，只改最关键的一段、不要代写', True, '', ['step3']),
                    make_item('短期学习规划', '排未来 1 周跟学、考前 3 到 14 天冲刺或假期短期打卡表，带防崩预案',
                              'shiyuanskill/references/plan.md',
                              '$shiyuanskill 按当前薄弱点帮我排一份未来一周的短期学习规划', False, '', ['step5']),
                ],
            },
            {
                'id': 'tools_meta',
                'name': '配套工具与维护',
                'sub': '练习单与字帖生成、课本准备、卡片规范与 Skill 一键更新',
                'items': [
                    make_item('练习单与生字字帖生成', '把语文词语表、英语单词表、课后写字表一键生成可打印 A4 田字格练习单、四线三格默写单与描红字帖',
                              'study-worksheet/SKILL.md',
                              '$study-worksheet 帮我把这份词语表或单词表生成可打印的 A4 练习单或描红字帖', False, '工具 Skill', ['step4']),
                    make_item('教材与课本准备', '归档课本照片/PDF 并查缺页糊页；缺书且为人教版时按需备选获取电子教材',
                              'study-material/SKILL.md',
                              '$study-material 帮我整理课本照片或查找对应年级的人教版电子课本', False, '配套 Skill', ['step2']),
                    make_item('安全更新助手', '联网检查并安全更新仓库内全部 Skill（含国内镜像兜底），绝不动学习记录',
                              'shiyuanskill-update/SKILL.md',
                              '$shiyuanskill-update 检查并把 shiyuanskill 更新到最新版', False, '配套 Skill', []),
                    make_item('卡片规范与网页回传', '11 类白底可互动/可打印学习卡规范，以及网页回传结果自动批改回写',
                              'shiyuanskill/references/page-spec.md',
                              '$shiyuanskill 帮我核对这张学习卡的完成反馈并更新学习记录', False, '规范', []),
                ],
            },
        ]

        # 自动发现 shiyuanskill/skills/ 下新增的其他子 Skill，避免日后扩充时漏展示
        known_top = {'shiyuanskill', 'study-material', 'shiyuanskill-update', 'study-worksheet', 'study-tool-builder'}
        if sbase and os.path.isdir(sbase):
            for name in sorted(os.listdir(sbase)):
                if name.startswith('.') or name in known_top:
                    continue
                skill_md = os.path.join(sbase, name, 'SKILL.md')
                if os.path.isfile(skill_md):
                    groups[-1]['items'].append(make_item(
                        name, '自动发现的扩展 Skill，点右侧复制口令调用或查看规则',
                        f'{name}/SKILL.md', f'${name} ', False, '扩展 Skill'
                    ))

        # 扫描「工具/」目录下的单文件离线 HTML 与前端项目子目录（含 index.html）
        tools_dir = _tools_dir()
        local_tools = []
        if os.path.isdir(tools_dir):
            for fn in sorted(os.listdir(tools_dir)):
                if fn.startswith('.'):
                    continue
                fp = os.path.join(tools_dir, fn)
                if os.path.isfile(fp) and fn.lower().endswith(('.html', '.htm')):
                    local_tools.append({
                        'name': os.path.splitext(fn)[0],
                        'file': fn,
                        'kind': '单文件',
                        'url': '/tools/' + urllib.parse.quote(fn),
                        'size': os.path.getsize(fp),
                    })
                elif os.path.isdir(fp):
                    entry = None
                    for cand in ('index.html', 'index.htm'):
                        if os.path.isfile(os.path.join(fp, cand)):
                            entry = cand
                            break
                    if entry:
                        local_tools.append({
                            'name': fn,
                            'file': f'{fn}/{entry}',
                            'kind': '项目目录',
                            'url': '/tools/' + urllib.parse.quote(fn) + '/',
                            'size': os.path.getsize(os.path.join(fp, entry)),
                        })

        tool_builder = {
            'exists': bool(sbase and os.path.isfile(os.path.join(sbase, 'study-tool-builder', 'SKILL.md'))),
            'skillRel': 'study-tool-builder/SKILL.md',
            'casesRel': 'study-tool-builder/references/cases.md',
            'casesExists': bool(sbase and os.path.isfile(os.path.join(sbase, 'study-tool-builder', 'references', 'cases.md'))),
            'buildCmd': '$study-tool-builder 我想开发一个学习小工具，请先从案例库匹配最接近的思路，帮我快速做出 1.0：',
            'collectCmd': '$study-tool-builder 请把这个工具或 GitHub 开源项目收进工具开发案例库：',
        }

        return {
            'ok': True,
            'linked': bool(sbase),
            'skillsRoot': sbase,
            'version': ver_info.get('version', ''),
            'updatedAt': ver_info.get('updated_at', ''),
            'summary': ver_info.get('summary', ''),
            'groups': groups,
            'toolBuilder': tool_builder,
            'localTools': local_tools,
            'toolsDir': tools_dir,
        }

    def api_study_skill_doc(self, qs):
        sbase = self._skills_base()
        if not sbase:
            raise FileNotFoundError('未找到 shiyuanskill 软链目录')
        rel = (qs.get('rel') or [''])[0].strip().lstrip('/')
        target = os.path.realpath(os.path.join(sbase, rel))
        if not target.startswith(sbase + os.sep) or not os.path.isfile(target):
            raise ValueError('无效的 Skill 文档路径')
        return {'ok': True, 'rel': rel, 'name': os.path.basename(target), 'content': _read_utf8(target)}

    def serve_study_tool_file(self, qs):
        tools_dir = _tools_dir()
        name = os.path.basename((qs.get('name') or [''])[0])
        target = os.path.realpath(os.path.join(tools_dir, name))
        if not name or not target.startswith(tools_dir + os.sep) or not os.path.isfile(target):
            return self._err('工具文件不存在', 404)
        with open(target, 'rb') as f:
            data = f.read()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def serve_study_tool_asset(self, rel):
        tools_dir = _tools_dir()
        rel_clean = (rel or '').lstrip('/')
        target = os.path.realpath(os.path.join(tools_dir, rel_clean))
        if not target.startswith(tools_dir + os.sep) and target != tools_dir:
            return self._err('工具文件不存在', 404)
        if os.path.isdir(target):
            for cand in ('index.html', 'index.htm'):
                p = os.path.join(target, cand)
                if os.path.isfile(p):
                    target = p
                    break
        if not os.path.isfile(target):
            return self._err('工具文件不存在', 404)
        ctype = mimetypes.guess_type(target)[0] or 'application/octet-stream'
        if ctype.startswith('text/') or ctype in ('application/javascript', 'application/json', 'image/svg+xml'):
            ctype += '; charset=utf-8'
        with open(target, 'rb') as f:
            data = f.read()
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def run_server(open_browser=True, custom_root=''):
    ensure_dirs()
    target_root = os.path.expanduser(custom_root) if custom_root else _study_root()
    if target_root:
        os.makedirs(target_root, exist_ok=True)
        write_json(SETTINGS_FILE, {'root': target_root})
    elif not os.path.exists(SETTINGS_FILE):
        write_json(SETTINGS_FILE, {'root': os.path.expanduser('~/Desktop/学习区')})
    httpd = ThreadingHTTPServer(('127.0.0.1', PORT), Handler)
    url = 'http://127.0.0.1:%d/' % PORT
    print('AI 学习个人助理已启动：%s' % url)
    print('学习区目录：%s' % _study_root())
    print('按 Ctrl+C 停止')
    if open_browser:
        try:
            import webbrowser
            webbrowser.open(url)
        except Exception:
            pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print('\n已停止')
    finally:
        httpd.server_close()


if __name__ == '__main__':
    custom_root = ''
    if '--root' in sys.argv:
        i = sys.argv.index('--root')
        if i + 1 < len(sys.argv):
            custom_root = sys.argv[i + 1]
    run_server(open_browser=('--no-browser' not in sys.argv and '--no-open' not in sys.argv), custom_root=custom_root)
