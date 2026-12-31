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
# 全学科六维认知诊断标签（基于 Newman 解题认知链 + K12 核心素养，向下兼容历史七类短标签）
ERROR_TYPES = ['审题理解', '知识概念', '方法迁移', '运算推演', '表达规范', '策略习惯']


def _normalize_error_category(raw_type, stuck_point='', topic=''):
    v = (raw_type or '').strip()
    ctx = ((stuck_point or '') + ' ' + (topic or '')).strip()
    for et in ERROR_TYPES:
        if et in v:
            return et
    if any(k in v for k in ('审题', '读题', '信息提取', '阅读理解')):
        return '审题理解'
    if any(k in v for k in ('概念', '知识', '记忆', '定义', '定理', '词汇')):
        return '知识概念'
    if any(k in v for k in ('迁移', '方法', '选法', '思路', '建模', '转化')):
        return '方法迁移'
    if any(k in v for k in ('规范', '表达', '格式', '书写', '单位')):
        return '表达规范'
    if any(k in v for k in ('策略', '习惯', '时间', '心态', '复查')):
        return '策略习惯'
    if any(k in v for k in ('计算', '运算', '推演', '过程', '步骤')):
        if '步骤' in v and any(k in ctx for k in ('列综合算式', '怎么列式', '辅助线', '模型', '思路', '不会转化', '想不到', '选什么方法', '入口', '反求')):
            return '方法迁移'
        return '运算推演'
    return ''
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
    """读取 ~/.shiyuanskill/config.json 中的学习区路径（支持单档案与多档案模式）。"""
    cfg_path = os.path.expanduser('~/.shiyuanskill/config.json')
    cfg = read_json(cfg_path, {})
    if not isinstance(cfg, dict):
        return ''
    if cfg.get('多档案模式') or cfg.get('多位学习者模式'):
        cur = cfg.get('当前默认') or ''
        smap = cfg.get('学习者目录') or cfg.get('学生目录') or {}
        if cur and isinstance(smap, dict) and smap.get(cur):
            return os.path.expanduser(str(smap[cur]))
    for k in ('学习区', 'study_dir', 'root', 'path'):
        val = cfg.get(k)
        if val:
            return os.path.expanduser(str(val))
    return ''


def _study_root():
    """定位包含 档案/产出/原件 的学习区根目录（自动优先读取 ~/.shiyuanskill/config.json）。"""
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
    raw = _read_utf8(os.path.join(study_root, '档案', '学习者.md'))
    if not raw:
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
        elif sec == '习惯与优势':
            data['traits']['优点'].append(_clean_md_inline(item))
        elif sec == '常见失分习惯':
            data['traits']['缺点'].append(_clean_md_inline(item))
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
            elif k == '卡点':
                entry['stuckPoint'] = v
            elif k == '提示情况':
                entry['hintStatus'] = v
            elif k == '状态':
                entry['status'] = v
            elif k == '下次复习':
                entry['nextReview'] = v
        entry['errorCategory'] = _normalize_error_category(entry['errorType'], entry['stuckPoint'], entry['topic'])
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


def parse_session_logs(study_root):
    """读取 档案/学习记录.md（全环节统一学习流水），按日期倒序返回。"""
    raw = _read_utf8(os.path.join(study_root, '档案', '学习记录.md'))
    items = []
    tables = _parse_md_tables(raw)
    if tables:
        for idx, r in enumerate(tables[0]['rows']):
            date_s = (r.get('日期') or '').strip()
            stage = (r.get('环节') or '').strip()
            subj = (r.get('学科') or '').strip()
            topic = (r.get('主题与内容') or r.get('主题') or '').strip()
            result = (r.get('完成与结果') or r.get('结果') or '').strip()
            nxt = (r.get('遗留问题或下一步') or r.get('下一步') or '').strip()
            if not (date_s or stage or topic or result):
                continue
            items.append({
                'idx': idx,
                'date': date_s,
                'stage': stage or '学习',
                'subject': subj,
                'topic': topic,
                'result': result,
                'next': nxt,
            })
    items.sort(key=lambda x: (x['date'], x['idx']), reverse=True)
    return items


def parse_study_overview(study_root):
    """读取学习区外层 学习近况总览.md，供个人档案顶部情况说明展示。"""
    p = os.path.join(study_root, '学习近况总览.md')
    raw = _read_utf8(p)
    if not raw.strip():
        return {'exists': False, 'updated': '', 'bullets': [], 'raw': ''}
    um = re.search(r'最后更新[：:]\s*(\d{4}-\d{2}-\d{2})', raw)
    updated = um.group(1) if um else ''
    bullets = []
    for ln in raw.splitlines():
        s = ln.strip()
        if s.startswith('- '):
            txt = re.sub(r'\*\*(.+?)\*\*', r'\1', s[2:].strip())
            if '：' in txt:
                k, v = txt.split('：', 1)
                bullets.append({'label': k.strip(), 'text': v.strip(), 'subs': []})
            elif ':' in txt:
                k, v = txt.split(':', 1)
                bullets.append({'label': k.strip(), 'text': v.strip(), 'subs': []})
            else:
                bullets.append({'label': '', 'text': txt, 'subs': []})
        elif ln.startswith('  - ') and bullets:
            bullets[-1]['subs'].append(ln.strip()[2:].strip())
    return {'exists': True, 'updated': updated, 'bullets': bullets, 'raw': raw}


def _clean_lesson_name(s):
    s = re.sub(r'[（(][^）)]*[）)]', '', s or '')
    return re.sub(r'\s+', '', s).strip()


def _lesson_page_set(s):
    if not s:
        return set()
    s = str(s)
    m = re.search(r'P\s*(\d{1,3})(?:\s*[–—\-~]\s*P?\s*(\d{1,3}))?', s, re.I)
    if m:
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        if b < a or b - a > 50:
            b = a
        return set(range(a, b + 1))
    m2 = re.search(r'[（(]\s*(\d{1,3})\s*[）)]', s)
    if m2:
        return {int(m2.group(1))}
    return set()


def _fmt_lesson_with_page(lesson_name, page):
    page = (page or '').strip()
    if not page:
        return lesson_name
    if not page.upper().startswith('P'):
        page = 'P' + page
    return '%s（%s）' % (lesson_name, page)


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


def update_lesson_step(study_root, lesson_name, step_key, status, subject='数学', page='', note_append=''):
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
    clean_target = _clean_lesson_name(lesson_name)
    target_pages = _lesson_page_set(page or lesson_name)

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
                row_subj = cells[headers.index('学科')] if '学科' in headers else ''
                row_clean = _clean_lesson_name(row_lesson)
                if row_subj and subject and row_subj != subject:
                    out_lines.append(line)
                    continue
                row_match = bool(row_clean) and not updated and row_clean == clean_target
                if row_match and target_pages:
                    rp = _lesson_page_set(row_lesson)
                    if rp and not (rp & target_pages):
                        row_match = False
                if row_match:
                    if col_name in headers:
                        cells[headers.index(col_name)] = new_val
                    if status == 'done' and '最近一次' in headers:
                        cells[headers.index('最近一次')] = today_str()
                    if '课时' in headers and not _lesson_page_set(row_lesson):
                        cells[headers.index('课时')] = _fmt_lesson_with_page(lesson_name, page)
                    if note_append and '备注' in headers:
                        ni = headers.index('备注')
                        old_n = cells[ni].strip()
                        if note_append not in old_n:
                            cells[ni] = ((old_n + '；') if old_n else '') + note_append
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
                        new_cells[headers.index('课时')] = _fmt_lesson_with_page(lesson_name, page)
                    if '学科' in headers:
                        new_cells[headers.index('学科')] = subject or '数学'
                    for k, cn in step_col_map.items():
                        if cn in headers:
                            new_cells[headers.index(cn)] = new_val if k == step_key else '未'
                    if note_append and '备注' in headers:
                        new_cells[headers.index('备注')] = note_append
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
            new_cells[headers.index('课时')] = _fmt_lesson_with_page(lesson_name, page)
        if '学科' in headers:
            new_cells[headers.index('学科')] = subject or '数学'
        for k, cn in step_col_map.items():
            if cn in headers:
                new_cells[headers.index(cn)] = new_val if k == step_key else '未'
        if note_append and '备注' in headers:
            new_cells[headers.index('备注')] = note_append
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
        book_subject = ''
        for kw in ('道德与法治', '体育与健康', '生物学', '地理图册', '语文', '数学', '英语', '科学', '物理', '化学', '历史', '地理', '音乐', '美术'):
            if kw in title:
                book_subject = kw
                break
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
                    l_clean = _clean_lesson_name(lesson)
                    l_pages = _lesson_page_set(r.get('课本页', ''))
                    for p in prog_list:
                        if book_subject and p.get('subject') and p['subject'] != book_subject:
                            continue
                        if _clean_lesson_name(p['lesson']) != l_clean:
                            continue
                        p_pages = _lesson_page_set(p['lesson'])
                        if l_pages and p_pages and not (l_pages & p_pages):
                            continue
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
                    # 有课时名，并且至少有知识点或起始页之一，就算已解析（目录骨架也可先让学生按课次预习）
                    'parsed': lesson not in ('', '未解析') and (bool(r.get('核心知识点', '').strip()) or bool(r.get('课本页', '').strip())),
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
    attach_lesson_pdf_info(study_root, out)
    return out


_PDF_MAP_CACHE = {'mtime': 0, 'data': {}}


def load_pdf_page_map(study_root):
    path = os.path.join(study_root, '档案', '课本PDF页码.json')
    try:
        mt = os.path.getmtime(path)
    except OSError:
        return {'books': {}}
    if mt != _PDF_MAP_CACHE['mtime']:
        try:
            data = json.loads(_read_utf8(path) or '{}')
        except Exception:
            data = {}
        _PDF_MAP_CACHE.update({'mtime': mt, 'data': data})
    return _PDF_MAP_CACHE['data']


def attach_lesson_pdf_info(study_root, textbooks):
    pm = load_pdf_page_map(study_root).get('books', {})
    for tb in textbooks:
        binfo = pm.get(os.path.basename(tb.get('file') or ''), None)
        for u_idx, u in enumerate(tb.get('units', [])):
            for l_idx, l in enumerate(u.get('lessons', [])):
                l['lessonId'] = '%s|%s|%s' % (tb['title'], l['name'], l.get('page') or '')
                l['unitName'] = u.get('name') or ''
                info = ((binfo or {}).get('lessons') or {}).get('%d:%d' % (u_idx, l_idx))
                if info and binfo:
                    pdf_rel = binfo.get('pdfRel') or ''
                    if pdf_rel and os.path.isfile(os.path.join(study_root, pdf_rel)):
                        l['pdf'] = {
                            'rel': pdf_rel,
                            'url': '/fs/' + urllib.parse.quote(pdf_rel),
                            'pdfStart': info.get('pdfStart'),
                            'pdfEnd': info.get('pdfEnd'),
                            'bpStart': info.get('bpStart'),
                            'bpEnd': info.get('bpEnd'),
                        }
    return textbooks


def _book_subject_from_title(title):
    for kw in ('道德与法治', '语文', '数学', '英语', '科学', '物理', '化学', '历史', '地理'):
        if kw in (title or ''):
            return kw
    return ''


def _norm_match_text(s):
    return ''.join(re.findall(r'[a-z0-9\u4e00-\u9fff]', str(s or '').lower()))


def match_outputs_to_lessons(textbooks, outputs):
    idx = []
    for tb in textbooks:
        bsubj = _book_subject_from_title(tb['title'])
        gm = re.search(r'([一二三四五六七八九])年级', tb['title'])
        gmap = {'一': '一', '二': '二', '三': '三', '四': '四', '五': '五', '六': '六'}
        gvol_short = ''
        if gm and gm.group(1) in gmap:
            gvol_short = gmap[gm.group(1)] + ('上' if '上册' in tb['title'] else ('下' if '下册' in tb['title'] else ''))
        for u in tb.get('units', []):
            for l in u.get('lessons', []):
                if not l.get('parsed'):
                    continue
                pdf = l.get('pdf') or {}
                idx.append({
                    'lessonId': l['lessonId'], 'bookTitle': tb['title'], 'bookSubject': bsubj,
                    'unitName': u.get('name') or '', 'lessonName': l['name'],
                    'gvolFull': (re.search(r'[一二三四五六七八九]年级[上下]册', tb['title'] or '').group(0)
                                 if re.search(r'[一二三四五六七八九]年级[上下]册', tb['title'] or '') else ''),
                    'page': l.get('page') or '', 'pageSet': _lesson_page_set(l.get('page') or ''),
                    'normName': _norm_match_text(l['name']), 'gvol': gvol_short,
                    'pdfRel': pdf.get('rel') or '', 'pdfStart': pdf.get('pdfStart'), 'pdfEnd': pdf.get('pdfEnd'),
                    'bpStart': pdf.get('bpStart'), 'bpEnd': pdf.get('bpEnd'),
                })
    suffixes = ('课前预习卡', '预习学案', '预习卡', '学课讲义', '学课记录', '总复习卡', '讲义')
    for o in outputs:
        dm = re.match(r'^\d{4}-\d{2}-\d{2}-(?:[^-]+)-(.+)$', o.get('stem') or '')
        short = dm.group(1) if dm else (o.get('stem') or '')
        n_short = _norm_match_text(short)
        n_core = n_short
        for suf in suffixes:
            if n_core.endswith(suf) and len(n_core) > len(suf) + 1:
                n_core = n_core[:-len(suf)]
        n_title = _norm_match_text(o.get('title'))
        n_sum = _norm_match_text((o.get('summary') or '')[:120])
        all_txt = ' '.join(str(o.get(k) or '') for k in ('stem', 'title', 'meta', 'summary'))
        p_hint = set()
        for phm in re.finditer(r'P\s*(\d{1,3})(?:\s*[–—-]\s*(?:P\s*)?(\d{1,3}))?', all_txt, re.I):
            pa = int(phm.group(1))
            pb = int(phm.group(2)) if phm.group(2) else pa
            if pa <= pb and pb - pa <= 60:
                p_hint.update(range(pa, pb + 1))
        best = None
        best_score = 0
        other_best = 0
        for c in idx:
            if o.get('subject') and c['bookSubject'] and o['subject'] != c['bookSubject']:
                continue
            nl = c['normName']
            if len(nl) < 2:
                continue
            sc = 0
            if n_core and nl in n_core:
                sc += 10
            elif n_short and len(n_short) >= 2 and n_short in nl:
                sc += 6
            if nl in n_title:
                sc += 4
            if p_hint and c['pageSet']:
                overlap_n = len(p_hint & c['pageSet'])
                sc += min(8, overlap_n * 2) if overlap_n else -5
            if c.get('gvolFull') and c['gvolFull'] in all_txt:
                sc += 12
            elif c.get('gvolFull'):
                other_full = re.findall(r'[一二三四五六七八九]年级[上下]册', all_txt)
                if other_full and c['gvolFull'] not in other_full:
                    sc -= 20
            if c['gvol'] and c['gvol'] in all_txt:
                sc += 4
            elif c['gvol'] and c['gvol'] + '册' in all_txt:
                sc += 4
            if best and c['bookTitle'] != best['bookTitle']:
                if sc > other_best:
                    other_best = sc
            if sc > best_score:
                if best and c['bookTitle'] != best['bookTitle']:
                    other_best = max(other_best, best_score)
                best_score = sc
                best = c
        if best and best_score >= 10:
            o['lessonMatch'] = {
                'lessonId': best['lessonId'], 'bookTitle': best['bookTitle'],
                'bookSubject': best['bookSubject'], 'lessonName': best['lessonName'],
                'unitName': best['unitName'], 'page': best['page'],
                'ambiguous': bool(other_best >= best_score and best_score >= 10),
            }
        else:
            o['lessonMatch'] = None
    return outputs


def _ts_dirname():
    return datetime.datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:4]


def backup_study_files(study_root, rel_files):
    bdir = os.path.join(BASE, 'data', '.backup-auto', _ts_dirname())
    os.makedirs(bdir, exist_ok=True)
    for rel in rel_files:
        src = os.path.join(study_root, rel)
        if os.path.isfile(src):
            dst = os.path.join(bdir, os.path.basename(rel))
            shutil.copy2(src, dst)
    return bdir


def _receipt_dirs(study_root):
    rdir = os.path.join(study_root, '档案', '学习回执')
    sdir = os.path.join(study_root, '档案', '卡片进度')
    os.makedirs(rdir, exist_ok=True)
    os.makedirs(sdir, exist_ok=True)
    return rdir, sdir


def _append_receipt_md(study_root, lines):
    md_path = os.path.join(study_root, '档案', '学习回执.md')
    existed = os.path.isfile(md_path)
    with open(md_path, 'a', encoding='utf-8') as f:
        if not existed:
            f.write('# 学习回执记录\n\n网页互动学习卡保存/完成的原始记录，只追加不覆盖。AI 核对写入掌握档位/错题台账后记录状态更新。\n\n')
        f.write('\n'.join(lines) + '\n\n')


def _step_for_kind(kind, card_title='', folder=''):
    t = (kind or '') + ' ' + (card_title or '') + ' ' + (folder or '')
    if '预习' in t:
        return 'preview'
    if '学课' in t or '讲义' in t or '总复习' in t:
        return 'learn'
    if '练习' in t or '巩固' in t or '听写' in t or '默写' in t or '自测' in t:
        return 'drill'
    return None


def extract_quiz_from_md(md_text, limit=8):
    """从学习卡 Markdown 中抽取题目、提示与答案，供课内练习页使用。
    练习标题含「做完再翻答案」等提示语时不误判为答案区；引用说明行（> ...）不并入题干。
    """
    raw = re.sub(r'^---\r?\n[\s\S]*?\r?\n---\r?\n', '', md_text or '')
    raw = re.sub(r'```[\s\S]*?```', '', raw)
    lines = raw.splitlines()
    blocks = []
    cur_sec = ''
    in_answer_directive = False
    answers_md = []
    sec_mode = 'other'
    ex_kw = r'试一试|练一练|练习|自测|快来试|做一做|闯关|小练|检验'
    for ln in lines:
        st = ln.strip()
        hm = re.match(r'^#{1,4}\s+(.+)$', st)
        if hm:
            cur_sec = hm.group(1)
            has_ex_kw = bool(re.search(ex_kw, cur_sec))
            is_ex = has_ex_kw and not re.match(r'^\d*\s*(参考)?答案', cur_sec)
            is_ans = ('答案' in cur_sec or '参考解答' in cur_sec) and not is_ex
            sec_mode = 'ex' if is_ex else ('ans' if is_ans else 'other')
            in_answer_directive = False
            continue
        if st.startswith(':::answer') or st.startswith(':::exercise-answer'):
            in_answer_directive = True
            sec_mode = 'other'
            continue
        if st == ':::' and in_answer_directive:
            in_answer_directive = False
            continue
        if in_answer_directive or sec_mode == 'ans':
            if st and not st.startswith(':::') and not st.startswith('>'):
                answers_md.append(st)
            continue
        if sec_mode == 'ex' or re.match(r'^(例\d*|例\s*[：:])', st):
            if not st or st.startswith(('![', '>', '#')) or st.startswith(':::'):
                continue
            m = re.match(r'^(\d{1,2})\s*[\.、]\s*(.+)$', st)
            hm1 = re.match(r'^提示\s*1\s*[：:]\s*(.+)$', st)
            hm2 = re.match(r'^提示\s*2\s*[：:]\s*(.+)$', st)
            hm0 = re.match(r'^提示\s*[：:]\s*(.+)$', st)
            if hm1 and blocks:
                blocks[-1]['hint1'] = hm1.group(1).strip()
            elif hm2 and blocks:
                blocks[-1]['hint2'] = hm2.group(1).strip()
            elif hm0 and blocks and not blocks[-1]['hint1']:
                blocks[-1]['hint1'] = hm0.group(1).strip()
            elif m:
                blocks.append({'num': int(m.group(1)), 'question': m.group(2).strip(), 'hint1': '', 'hint2': '', 'answer': ''})
            elif blocks and not st.startswith(('-', '做完', '完成后')) and len(blocks[-1]['question']) < 150 and not blocks[-1]['question'].endswith(('？', '?')):
                blocks[-1]['question'] += ' ' + st
    ans_map = {}
    cur_n = None
    for a in answers_md:
        am = re.match(r'^(\d{1,2})\s*[\.、]\s*(.+)$', a)
        if am:
            cur_n = int(am.group(1))
            ans_map[cur_n] = am.group(2).strip()
        elif cur_n is not None and len(a) < 90 and not a.startswith(('-', '#')) and not a.startswith('做完'):
            ans_map[cur_n] += ' ' + a
    for b in blocks:
        if b['num'] in ans_map:
            b['answer'] = ans_map[b['num']]
    out = []
    for b in blocks:
        if 4 <= len(b['question']) <= 220:
            out.append(b)
        if len(out) >= limit:
            break
    return out


_QTYPE_OPEN_FORBID_RE = re.compile(
    r'下列|下面|哪一|哪个|哪项|哪组|哪句|哪位|正确|错误|不符|选项|选出|选择|加点|以上|以下|如图|看图|划线|画线|读音相同|读音不同|书写有误'
)


def _clean_qbank_math_text(s):
    """清理开源题库里残留的轻量 LaTeX 符号，避免打印试卷出现 $18$ 或 \\text{、}。"""
    t = str(s or '')
    if not t:
        return ''
    if '$' not in t and '\\' not in t:
        return t
    t = re.sub(r'\\text\{([^}]*)\}', r'\1', t)
    t = re.sub(r'\\frac\{([^{}]+)\}\{([^{}]+)\}', r'\1/\2', t)
    for src, dst in (
        ('\\times', '×'), ('\\div', '÷'), ('\\cdot', '·'), ('\\pm', '±'),
        ('\\le', '≤'), ('\\leq', '≤'), ('\\ge', '≥'), ('\\geq', '≥'),
        ('\\neq', '≠'), ('\\approx', '≈'), ('\\cdots', '…'), ('\\ldots', '…'),
        ('\\circ', '°'), ('\\degree', '°'), ('\\%', '%'), ('\\,', ' '), ('\\;', ' '),
    ):
        t = t.replace(src, dst)
    t = t.replace('$$', '').replace('$', '')
    return re.sub(r'[ \t]{2,}', ' ', t).strip()


def _infer_paper_qtype(raw_type, stem, options=None, subj=''):
    rt = str(raw_type or '').strip().lower()
    st = str(stem or '')
    is_sci = subj in ('数学', '物理', '化学', '科学')
    apply_lbl = '应用题' if is_sci else '简答题'
    if rt in ('single_choice', 'multiple_choice', 'choice') or (isinstance(options, dict) and options) or re.search(r'(?:^|\n)\s*A[\.、．]', st):
        return 'choice', '选择题'
    if rt in ('fill_blank', 'fill', 'blank') or re.search(r'_{2,}|（\s{2,}）|\(\s{2,}\)|填空', st):
        return 'fill', '填空题'
    if rt in ('solution', 'apply', 'short_answer', 'essay', 'calculation', 'proof'):
        return 'apply', apply_lbl
    if re.search(r'求|计算|解方程|证明|多少|一共|还剩|平均|几倍|为什么|说说|简述|概括|谈谈|写出', st):
        return 'apply', apply_lbl
    return 'fill', '填空题'


def _can_convert_open(raw_type, stem, opts, ans_key):
    if str(raw_type or '').lower() != 'single_choice' or not isinstance(opts, dict) or not opts:
        return False, ''
    ak = str(ans_key or '').strip().upper()
    if len(ak) != 1 or ak not in opts:
        return False, ''
    ans_txt = _clean_qbank_math_text(opts.get(ak) or '').strip()
    if not ans_txt or len(ans_txt) > 48:
        return False, ''
    if re.search(r'以上都|全部|都对|都不对|A和B|B和C|无法确定', ans_txt):
        return False, ''
    if _QTYPE_OPEN_FORBID_RE.search(stem or ''):
        return False, ''
    if not re.search(r'[？?]|什么|谁|哪|几|多少|怎么|怎样|为什么', stem or ''):
        return False, ''
    return True, ans_txt


def _clean_wrong_stem(q):
    s = str(q or '').strip()
    # 去掉「（当时写…）」这类历史作答备注，避免把上次错误答案带到新试卷题干上；保留正常填空括号
    s = re.sub(r'[（(]\s*(?:孩子|当时|曾|上次)[^）)]*[）)]', '', s)
    s = re.sub(r'\s{2,}', ' ', s).strip(' ，,；;')
    return s.strip()


def _parse_volume_and_grade(text):
    s = str(text or '')
    cn = '一二三四五六'
    for g in cn:
        for v in ('上册', '下册'):
            if g + '年级' + v in s:
                return g + '年级' + v, cn.index(g) + 1
    for g in cn:
        for v0, vfull in (('上', '上册'), ('下', '下册')):
            tag = g + v0
            m = re.search(r'(?:^|[^一-鿿])' + tag + r'(?:$|[^一-鿿])', s)
            if m:
                return g + '年级' + vfull, cn.index(g) + 1
    return '', 0


def build_paper_bank(study_root):
    """汇总本地可用真实题目：错题台账（错题题干剥离孩子作答备注）+ 练习/预习卡中的题目（含精确单元册次归属）。"""
    tbs = parse_textbooks(study_root, parse_progress(study_root))
    tb_by_book = {tb['title']: tb for tb in tbs}
    pool = []
    seen_q = {}
    bank_stats = {'skippedImg': 0}

    # 1) 错题台账
    ledger = parse_ledger(study_root)
    for it in ledger.get('items', []):
        raw_q = it.get('question') or ''
        q = _clean_wrong_stem(raw_q)
        if len(q) < 2:
            continue
        subj = ''
        sg = it.get('subjectGrade') or ''
        for kw in ('数学', '语文', '英语', '科学', '物理', '化学'):
            if kw in sg or kw in (it.get('source') or ''):
                subj = kw
                break
        vol, grade = _parse_volume_and_grade(sg + ' ' + (it.get('location') or ''))
        book_title = ''
        if subj and grade:
            gcn = '一二三四五六'[grade - 1] if 1 <= grade <= 6 else ''
            vfull = '上册' if vol.endswith('上册') else ('下册' if vol.endswith('下册') else '')
            cands = [t for t in tbs if _book_subject_from_title(t['title']) == subj and gcn and (gcn + '年级') in t['title'] and vfull and vfull in t['title']]
            if cands:
                # 优先人教/统编（二上数学这类只有一本的也能直接对上）
                book_title = cands[0]['title']
        unit_name = ''
        loc = it.get('location') or ''
        um = re.search(r'(第[一二三四五六七八九十]+单元[^\s，,（(]*)', loc)
        if um and book_title in tb_by_book:
            u_prefix = re.search(r'第[一二三四五六七八九十]+单元', um.group(1)).group(0)
            for u in tb_by_book[book_title].get('units', []):
                if u['name'].startswith(u_prefix):
                    unit_name = u['name']
                    break
        st = it.get('status') or ''
        weak = not ('讲得出' in st or '关闭' in st)
        due_st, due_days = _due_status(it.get('nextReview') or '')
        kp = (it.get('topic') or '').strip() or '未标知识点'
        ans = (it.get('method') or '').strip()
        ana_parts = []
        if it.get('keyPoint'):
            ana_parts.append('重难点：' + it['keyPoint'])
        if it.get('stuckPoint') and it['stuckPoint'] != '—':
            ana_parts.append('易错点：' + it['stuckPoint'])
        qt_code, qt_lbl = _infer_paper_qtype(it.get('questionType') or '', q, None, subj or '数学')
        item = {
            'id': 'ledger:' + it['id'],
            'sourceType': '错题台账',
            'qType': qt_code,
            'qTypeLabel': qt_lbl,
            'rawStem': q,
            'correctOptionText': '',
            'canConvertOpen': False,
            'question': q,
            'answer': ans,
            'analysis': '；'.join(ana_parts),
            'subject': subj or '数学',
            'knowledgePoint': kp,
            'bookTitle': book_title,
            'unitName': unit_name,
            'volume': vol,
            'grade': grade,
            'lessonName': '',
            'page': '',
            'weak': weak,
            'dueStatus': due_st,
            'status': st,
            'sourceLabel': '错题台账 · ' + it['id'] + ((' · 下次复习 ' + it['nextReview']) if it.get('nextReview') else ''),
        }
        nkey = 'q:' + _norm_match_text(q)[:50]
        pool.append(item)
        seen_q[nkey] = item

    # 2) 学习卡题目（只取预习/练习类卡，跳过诊断报告/规划/手卡）
    outputs = match_outputs_to_lessons(tbs, scan_outputs(study_root))
    for o in outputs:
        folder = str(o.get('folder') or '')
        kind = str(o.get('kind') or '')
        is_practice = folder in ('预习卡', '练习记录') or (('练习' in kind or '预习卡' in kind or '听写' in kind) and '手卡' not in kind and '诊断' not in kind)
        if not is_practice or not o.get('files', {}).get('md'):
            continue
        raw = _read_utf8(os.path.join(study_root, o['files']['md']['rel']))
        qs = extract_quiz_from_md(raw, limit=40)
        m = o.get('lessonMatch') or {}
        vol, grade = _parse_volume_and_grade(m.get('bookTitle') or '')
        subj = m.get('bookSubject') or o.get('subject') or ''
        skipped_img_n = 0
        for idx, q in enumerate(qs):
            qt = re.sub(r'\s+', ' ', str(q.get('question') or '')).strip()
            if len(qt) < 4:
                continue
            # 无可靠对应配图的「看图/如图」题不直接印进纯文字卷，避免印出没法作答的残题
            if re.search(r'看图|如图|下图|上图|图中|下面的数轴|下列图形|下面的图形', qt):
                bank_stats['skippedImg'] += 1
                continue
            nkey = 'q:' + _norm_match_text(qt)[:50]
            qt_code, qt_lbl = _infer_paper_qtype('', qt, None, subj or '数学')
            item = {
                'id': 'card:' + o['id'] + ':' + str(idx),
                'sourceType': '学习卡',
                'qType': qt_code,
                'qTypeLabel': qt_lbl,
                'rawStem': qt,
                'correctOptionText': '',
                'canConvertOpen': False,
                'question': qt,
                'answer': str(q.get('answer') or '').strip(),
                'analysis': '',
                'subject': subj or '数学',
                'knowledgePoint': (m.get('lessonName') or o.get('title') or ''),
                'bookTitle': m.get('bookTitle') or '',
                'unitName': m.get('unitName') or '',
                'volume': vol,
                'grade': grade,
                'lessonName': m.get('lessonName') or '',
                'page': m.get('page') or '',
                'weak': False,
                'dueStatus': 'none',
                'status': '',
                'sourceLabel': '学习卡 · ' + (o.get('title') or ''),
            }
            if nkey in seen_q:
                prev = seen_q[nkey]
                if not prev.get('answer') and item.get('answer'):
                    # 优先保留带答案的版本内容补到前一条答案上（保留原错题 id 不变）
                    prev['answer'] = item['answer']
                continue
            pool.append(item)
            seen_q[nkey] = item

    # 3) 开源真题库（由 study-question-bank 下载到 原件/题库/**/*.json）
    qbank_dir = os.path.join(study_root, '原件', '题库')
    qbank_packs = 0
    subj_map = {
        'math': '数学', 'chinese': '语文', 'english': '英语', 'physics': '物理',
        'chemistry': '化学', 'biology': '生物', 'history': '历史',
        'geography': '地理', 'politics': '政治', 'science': '科学',
    }
    cn_grades = {1: '一', 2: '二', 3: '三', 4: '四', 5: '五', 6: '六', 7: '七', 8: '八', 9: '九'}
    if os.path.isdir(qbank_dir):
        for root_d, _, fns in os.walk(qbank_dir):
            for fn in sorted(fns):
                if not fn.endswith('.json') or fn.startswith('.'):
                    continue
                fp = os.path.join(root_d, fn)
                try:
                    data = json.loads(_read_utf8(fp) or '{}')
                except Exception:
                    continue
                if not isinstance(data, dict) or not isinstance(data.get('questions'), list):
                    continue
                meta = data.get('meta') or {}
                qbank_packs += 1
                bank_id = meta.get('id') or os.path.splitext(fn)[0]
                bank_title = meta.get('title') or bank_id
                bank_subj = subj_map.get(meta.get('subject') or '', meta.get('subject') or '数学')
                for idx, q in enumerate(data['questions']):
                    if not isinstance(q, dict):
                        continue
                    qt = _clean_qbank_math_text(re.sub(r'\s+', ' ', str(q.get('text') or '')).strip())
                    if len(qt) < 4:
                        continue
                    if re.search(r'看图|如图|下图|上图|图中|下面的数轴|下列图形|下面的图形', qt):
                        bank_stats['skippedImg'] += 1
                        continue
                    opts = q.get('options')
                    if isinstance(opts, dict) and opts:
                        opt_line = '  '.join('%s. %s' % (k, _clean_qbank_math_text(str(v).strip())) for k, v in opts.items())
                        full_q = qt + '\n' + opt_line
                    else:
                        full_q = qt
                    nkey = 'q:' + _norm_match_text(qt)[:50]
                    if nkey in seen_q:
                        continue
                    g_num = q.get('grade') if isinstance(q.get('grade'), int) else 0
                    sem_raw = str(q.get('semester') or '').replace('册', '').strip()
                    vol = ''
                    if g_num in cn_grades and sem_raw in ('上', '下'):
                        vol = cn_grades[g_num] + '年级' + sem_raw + '册'
                    subj = subj_map.get(q.get('subjectKey') or '', bank_subj)
                    raw_qt = str(q.get('questionType') or '')
                    qt_code, qt_lbl = _infer_paper_qtype(raw_qt, qt, opts, subj)
                    ans_clean = _clean_qbank_math_text(str(q.get('answer') or '').strip())
                    ana_clean = _clean_qbank_math_text(str(q.get('analysis') or '').strip())
                    can_open, open_ans = _can_convert_open(raw_qt, qt, opts, ans_clean)
                    book_title = ''
                    if subj and g_num in cn_grades and sem_raw in ('上', '下'):
                        gcn = cn_grades[g_num]
                        vfull = sem_raw + '册'
                        cands = [t for t in tbs if _book_subject_from_title(t['title']) == subj and (gcn + '年级') in t['title'] and vfull in t['title']]
                        if cands:
                            book_title = cands[0]['title']
                    src_str = str(q.get('source') or '')
                    unit_name = ''
                    um = re.search(r'第\s*([一二三四五六七八九十\d]+)\s*单元', src_str)
                    if um and book_title in tb_by_book:
                        u_tok = um.group(1)
                        num_to_cn = {'1': '一', '2': '二', '3': '三', '4': '四', '5': '五', '6': '六', '7': '七', '8': '八', '9': '九', '10': '十'}
                        u_cn = num_to_cn.get(u_tok, u_tok)
                        u_prefix = '第' + u_cn + '单元'
                        for u in tb_by_book[book_title].get('units', []):
                            if u['name'].startswith(u_prefix):
                                unit_name = u['name']
                                break
                    kps = q.get('knowledgePoints') or []
                    kp = '、'.join(str(x) for x in kps[:2]) if isinstance(kps, list) and kps else (src_str or bank_title)
                    item = {
                        'id': 'qbank:' + bank_id + ':' + str(q.get('id') or idx),
                        'sourceType': '真题库',
                        'bankId': bank_id,
                        'bankTitle': bank_title,
                        'qType': qt_code,
                        'qTypeLabel': qt_lbl,
                        'rawStem': qt,
                        'correctOptionText': open_ans,
                        'canConvertOpen': can_open,
                        'question': full_q,
                        'answer': ans_clean,
                        'analysis': ana_clean,
                        'subject': subj,
                        'knowledgePoint': kp,
                        'bookTitle': book_title,
                        'unitName': unit_name,
                        'volume': vol,
                        'grade': g_num,
                        'lessonName': '',
                        'page': '',
                        'weak': False,
                        'dueStatus': 'none',
                        'status': '',
                        'sourceLabel': '真题库 · ' + bank_title + ((' · ' + src_str) if src_str else ''),
                    }
                    pool.append(item)
                    seen_q[nkey] = item

    # 薄弱考点真实统计：台账薄弱知识点 + 掌握档位里「见过/会做」的知识点
    weak_kps = []
    for it in pool:
        if it['weak'] and it['sourceType'] == '错题台账' and it['knowledgePoint'] not in weak_kps:
            weak_kps.append(it['knowledgePoint'])
    try:
        mastery = parse_mastery(study_root)
        for it in mastery.get('items', []):
            t = (it.get('tier') or '').strip()
            if t in ('见过', '会做') and it.get('topic') and it['topic'] not in weak_kps:
                weak_kps.append(it['topic'])
    except Exception:
        pass

    ledger_count = sum(1 for x in pool if x['sourceType'] == '错题台账')
    card_count = sum(1 for x in pool if x['sourceType'] == '学习卡')
    qbank_count = sum(1 for x in pool if x['sourceType'] == '真题库')
    return {
        'ok': True,
        'items': pool,
        'weakPointCount': len(weak_kps),
        'weakPoints': weak_kps[:30],
        'stats': {
            'total': len(pool),
            'ledgerCount': ledger_count,
            'cardCount': card_count,
            'qbankCount': qbank_count,
            'qbankPacks': qbank_packs,
            'skippedImg': bank_stats['skippedImg'],
        },
    }



KN_STATES = {
    'mastered': ('已掌握', '#16a34a', '#dcfce7'),
    'unmastered': ('未掌握', '#dc2626', '#fee2e2'),
    'review': ('需要复核', '#d97706', '#fef3c7'),
    'verify': ('待验证', '#2563eb', '#dbeafe'),
    'unseen': ('未接触', '#64748b', '#f1f5f9'),
}


def _rec_subject(rec):
    s = (rec.get('subject') or '').strip()
    if s:
        return s
    sg = (rec.get('subjectGrade') or '').strip()
    for kw in ('数学', '语文', '英语', '科学', '物理', '化学'):
        if kw in sg:
            return kw
    return ''


_KN_STOP_TOKENS = {'练习', '复习', '整理', '解决问题', '单元', '计算', '方法', '知识', '掌握', '应用', '解决', '问题', '减法', '加法', '乘法', '除法', '单位', '换算', '以内', '两位数', '一个', '一下', '初步', '认识'}


def _norm_topic_kw(s):
    # 注意：不能删掉括号内容，像「100以内两位数减两位数（退位减）」的「退位减」正是课名关键词
    s = str(s or '').strip()
    s = re.sub(r'[\s·•—\-–：:；;，,、（）()【】\[\]]', '', s)
    return s


def _match_records_to_lesson(l, tb, records, kind):
    """给课次匹配掌握档位或错题台账记录：只在有明确文本依据时匹配，避免把初一/五年级记录或泛词硬塞到低年级课上。
    返回 [(score, rec, how), ...]，最多保留 3 条最相关记录。"""
    out = []
    lname = _clean_lesson_name(l.get('name') or '')
    ltopic = str(l.get('topic') or '')
    unit_name = l.get('unitName') or ''
    u_cn = ''
    um = re.search(r'第[一二三四五六七八九十]+单元', unit_name)
    if um:
        u_cn = um.group(0)
    subj = l.get('subject') or ''
    for rec in records:
        r_subj = _rec_subject(rec)
        if r_subj and subj and r_subj != subj:
            continue
        r_loc = rec.get('location') or ''
        r_sg = rec.get('subjectGrade') or ''
        r_brief = rec.get('briefPath') or ''
        r_topic = rec.get('topic') or ''
        where_loc = r_loc + ' ' + r_sg
        # 年级册次冲突检查：记录写了明确年级/册次且与课次不符则跳过（如初一年级/五年级记录不塞给二年级）
        r_vol, r_grade = _parse_volume_and_grade(where_loc)
        l_vol = l.get('volume') or ''
        l_grade = l.get('gradeNum') or 0
        if r_grade and l_grade and r_grade != l_grade:
            continue
        if r_vol and l_vol and r_vol != l_vol:
            continue
        if '初中' in where_loc or '初一' in where_loc or '七年级' in where_loc:
            if l_grade and l_grade <= 6:
                continue

        score = 0
        how = ''
        rk = _norm_topic_kw(r_topic)
        r_all_norm = _norm_topic_kw(r_topic + ' ' + r_loc + ' ' + r_brief)
        is_generic_lesson = lname.startswith(('练习', '整理', '复习', '解决问题', '单元')) or len(lname) < 2
        has_progress = bool(l.get('progress') and l.get('progress', {}).get('started'))

        # 1) 课名直接出现在记录的知识点/位置/简报里（最强依据，未学课有错题也照样挂得上）
        if not is_generic_lesson and lname and len(lname) >= 2 and lname in r_all_norm:
            score += 12
            how = '记录直接提及课名「%s」' % lname
        else:
            # 2) 非泛化课名，去掉「认识/学习/初步」后的核心词（>=2 字且不在泛词表）直接出现在知识点里
            core = re.sub(r'^(认识|学习|初步)', '', lname)
            if (not is_generic_lesson) and core and len(core) >= 2 and core not in _KN_STOP_TOKENS and core in rk:
                score += 8
                how = '知识点含课名核心词「%s」' % core
            # 3) 只有「这节课确实学过（有进度）」才关联同单元（同年级册次）的档位/错题记录，承接其下次检测日期；
            #    绝不把一条错题/档位仅凭同单元或泛词染红一串没学过的课。
            elif has_progress and u_cn and u_cn in r_loc:
                score += 7
                how = '本课已有学习进度，且与记录同属%s（同册），承接该单元检测/复习安排' % u_cn

        if score >= 6:
            out.append((score, rec, how))
    # 按分数降序，高分优先
    out.sort(key=lambda x: -x[0])
    return out[:3]


def _knet_classify(l, m_list, l_list):
    """五状态互斥分类：优先级自上而下，每个考点只属于一类，返回 (state, reason, evidenceList, actionStage)。"""
    today = datetime.date.today().isoformat()
    all_errs = list(l_list)
    open_errs = [x for x in all_errs if not any(k in (x.get('status') or '') for k in ('关闭', '讲得出', '会变', '已掌握'))]
    prog = l.get('progress')
    tiers = [m.get('tier') for m in m_list if m.get('tier') in ('见过', '会做', '会变', '讲得出')]
    prog_tier = (prog.get('tier') or '') if prog else ''
    if prog_tier in ('见过', '会做', '会变', '讲得出'):
        tiers.append(prog_tier)
    best_tier = ''
    for t in ('讲得出', '会变', '会做', '见过'):
        if t in tiers:
            best_tier = t
            break
    has_started = bool(prog and (prog.get('started') or prog.get('doneSteps', 0) > 0))

    evidence = []
    if prog:
        steps = prog.get('steps') or {}
        pv = (steps.get('preview') or {}).get('raw') or '未'
        ln = (steps.get('learn') or {}).get('raw') or '未'
        dr = (steps.get('drill') or {}).get('raw') or '未'
        evidence.append('课时进度（页码已核对）：预习「%s」· 学课「%s」· 练习「%s」，档位「%s」' % (pv[:20], ln[:20], dr[:20], prog.get('tier') or '—'))
    for m in m_list:
        evidence.append('掌握档位：%s「%s」（判定 %s，下次检测 %s）——%s' % (
            m.get('topic') or '', m.get('tier') or '', m.get('date') or '', m.get('nextReview') or '未写', (m.get('basis') or '')[:50]))
    for x in all_errs:
        evidence.append('错题台账 %s（%s）：状态「%s」，知识点「%s」，下次复习 %s' % (
            x.get('id') or '', x.get('location') or '', x.get('status') or '', (x.get('topic') or '')[:30], x.get('nextReview') or '未写'))

    # 1. 未掌握：未解决错题 或 掌握档位「见过」
    if open_errs or best_tier == '见过':
        r_parts = []
        if open_errs:
            ids = '、'.join(x.get('id') or '' for x in open_errs[:2])
            r_parts.append('%s 错题尚未过关（%s）' % (ids, open_errs[0].get('status') or '待辅导'))
        if best_tier == '见过':
            r_parts.append('档位「见过」（眼熟但还不能独立调出）')
        return 'unmastered', '；'.join(r_parts), evidence, 'drill'

    # 2. 需要复核：已有学习/档位/错题记录，且明确写下的下次检测/复测日期已到
    dates = []
    for m in m_list:
        ds = m.get('nextReview') or ''
        mm = re.search(r'\d{4}-\d{2}-\d{2}', ds)
        if mm:
            dates.append((mm.group(0), '掌握档位下次检测'))
    for x in all_errs:
        ds = x.get('nextReview') or ''
        mm = re.search(r'\d{4}-\d{2}-\d{2}', ds)
        if mm:
            dates.append((mm.group(0), '错题下次复习'))
    dates.sort(key=lambda z: z[0])
    if dates and (m_list or has_started or all_errs):
        earliest, src_label = dates[0]
        due_st, due_days = _due_status(earliest)
        if due_st in ('overdue', 'today'):
            when = '今天到期' if due_st == 'today' else ('已过期 %d 天' % abs(due_days or 0))
            return 'review', '%s %s（%s），需要复核确认' % (src_label, earliest, when), evidence, 'drill'

    # 3. 已掌握：档位「会变/讲得出」且无未解错题、未到期复核
    if best_tier in ('会变', '讲得出'):
        top_m = next((x for x in m_list if x.get('tier') == best_tier), m_list[0] if m_list else None)
        dt = (top_m.get('date') if top_m else '') or ''
        nxt = (top_m.get('nextReview') if top_m else '') or ''
        src_lbl = '掌握档位表' if top_m else '课时进度表'
        r = '%s判定「%s」' % (src_lbl, best_tier)
        if dt:
            r += '（%s）' % dt
        if nxt:
            r += '，下次检测 %s 尚未到期' % nxt
        return 'mastered', r, evidence, 'drill'

    # 4. 未接触：无进度、无档位、无错题记录
    if not has_started and not m_list and not all_errs:
        return 'unseen', '尚无课时进度、掌握档位或错题记录', evidence, 'preview'

    # 5. 待验证：已接触但证据不足以判稳定掌握（剩下的已接触项）
    if best_tier == '会做':
        r = '档位刚到「会做」（能独立做但还需变式或复述验证是否真稳）'
        stage = 'drill'
    else:
        pv_st = (prog.get('steps', {}).get('preview') or {}).get('done') if prog else False
        ln_st = (prog.get('steps', {}).get('learn') or {}).get('done') if prog else False
        dr_st = (prog.get('steps', {}).get('drill') or {}).get('done') if prog else False
        bits = []
        if pv_st:
            bits.append('已预习')
        if ln_st:
            bits.append('已学课')
        if dr_st:
            bits.append('已练习')
        r = '%s，但还没有明确掌握档位判定，需小测验证' % ('、'.join(bits) if bits else '有接触记录')
        stage = 'drill' if ln_st else 'learn'
    return 'verify', r, evidence, stage


def build_knowledge_net(study_root):
    progress = parse_progress(study_root)
    textbooks = parse_textbooks(study_root, progress)
    mastery_items = parse_mastery(study_root).get('items', [])
    ledger_items = parse_ledger(study_root).get('items', [])

    all_items = []
    books_meta = []
    used_m_ids = set()
    used_l_ids = set()
    used_prog_ids = set()

    for tb in textbooks:
        title = tb['title']
        subj = _book_subject_from_title(title)
        vol, grade_num = _parse_volume_and_grade(title)
        books_meta.append({
            'title': title, 'subject': subj, 'volume': vol,
            'grade': grade_num, 'unitCount': len(tb.get('units', [])),
        })
        for u in tb.get('units', []):
            for l in u.get('lessons', []):
                if not l.get('parsed'):
                    continue
                l_info = dict(l)
                l_info['unitName'] = u['name']
                l_info['subject'] = subj
                l_info['volume'] = vol
                l_info['gradeNum'] = grade_num
                m_hits = _match_records_to_lesson(l_info, tb, mastery_items, 'mastery')
                l_hits = _match_records_to_lesson(l_info, tb, ledger_items, 'ledger')
                m_list = [x[1] for x in m_hits]
                l_list = [x[1] for x in l_hits]
                for m in m_list:
                    used_m_ids.add(id(m))
                for x in l_list:
                    used_l_ids.add(id(x))
                state, reason, evidence, stage = _knet_classify(l_info, m_list, l_list)
                sl, scol, sbg = KN_STATES[state]
                prog = l.get('progress')
                if prog:
                    used_prog_ids.add(id(prog))
                all_items.append({
                    'id': l['lessonId'],
                    'bookTitle': title, 'subject': subj, 'volume': vol, 'grade': grade_num,
                    'unitName': u['name'], 'lessonName': l['name'], 'page': l.get('page') or '',
                    'topic': l.get('topic') or '', 'keyPoint': l.get('keyPoint') or '',
                    'prereq': l.get('prereq') or '', 'confuse': l.get('confuse') or '',
                    'method': l.get('method') or '', 'pdf': l.get('pdf'),
                    'hasProgress': bool(prog),
                    'steps': {k: (prog['steps'][k]['done'] if prog and prog.get('steps') else False) for k in ('preview', 'learn', 'drill')},
                    'state': state, 'stateLabel': sl, 'color': scol, 'bg': sbg,
                    'reason': reason, 'evidence': evidence, 'actionStage': stage,
                    'fromExtra': False,
                })

    # 档案里有、但没匹配到当前 8 本课本任何课时的考点单独列一组，不强行塞错课本也不悄悄丢掉
    extra_map = {}
    for m in mastery_items:
        if id(m) not in used_m_ids and (m.get('topic') or '').strip():
            subj = m.get('subject') or '数学'
            key = (subj or '') + '|' + _norm_topic_kw(m['topic'])
            extra_map.setdefault(key, {'m': [], 'l': [], 'topic': m['topic'], 'subject': subj, 'location': m.get('location') or ''})['m'].append(m)
    for x in ledger_items:
        if id(x) not in used_l_ids and (x.get('topic') or '').strip():
            subj = _rec_subject(x) or '数学'
            # 先按 学科+归一化知识点 合并；找不到再退到 归一化知识点 匹配已建的档位补充项
            key = (subj or '') + '|' + _norm_topic_kw(x['topic'])
            if key not in extra_map:
                alt = next((kk for kk in extra_map if kk.endswith('|' + _norm_topic_kw(x['topic']))), None)
                key = alt or key
            extra_map.setdefault(key, {'m': [], 'l': [], 'topic': x['topic'], 'subject': subj, 'location': x.get('location') or ''})['l'].append(x)
    # 课时进度表里已学过、但没匹配到当前 8 本课本课次的记录也收进补充考点，不丢进度
    for p in progress:
        if id(p) not in used_prog_ids and p.get('started'):
            subj = p.get('subject') or ''
            lname_clean = _clean_lesson_name(p.get('lesson') or '')
            key = 'prog|' + subj + '|' + lname_clean
            extra_map.setdefault(key, {'m': [], 'l': [], 'topic': lname_clean or (p.get('lesson') or ''), 'subject': subj or '其他', 'location': (p.get('lesson') or '')[:24], 'prog': p})
            extra_map[key]['prog'] = p

    extra_items = []
    for k, d in extra_map.items():
        prog = d.get('prog')
        # 有进度或档位/错题即说明接触过（progress 为 None 时 has_started=False，由 m_list/all_errs 判已接触）
        state, reason, evidence, stage = _knet_classify({'progress': prog, 'name': d['topic'], 'topic': ''}, d['m'], d['l'])
        sl, scol, sbg = KN_STATES[state]
        vol, gn = _parse_volume_and_grade(d['location'])
        extra_items.append({
            'id': 'extra:' + str(len(extra_items)) + ':' + hashlib.md5(k.encode('utf-8')).hexdigest()[:8],
            'bookTitle': '档案补充考点（未匹配到当前课本课次）', 'subject': d['subject'], 'volume': vol, 'grade': gn,
            'unitName': d['location'][:24] or '来自课时进度/掌握档位/错题台账', 'lessonName': d['topic'][:28], 'page': '',
            'topic': d['topic'], 'keyPoint': '', 'prereq': '', 'confuse': '', 'method': '', 'pdf': None,
            'hasProgress': bool(prog),
            'steps': {kk: (prog['steps'][kk]['done'] if prog and prog.get('steps') else False) for kk in ('preview', 'learn', 'drill')},
            'state': state, 'stateLabel': sl, 'color': scol, 'bg': sbg,
            'reason': reason, 'evidence': evidence, 'actionStage': stage,
            'fromExtra': True,
        })
    if extra_items:
        books_meta.append({'title': '档案补充考点（未匹配到当前课本课次）', 'subject': '其他', 'volume': '', 'grade': 0, 'unitCount': len(extra_items)})
    all_items.extend(extra_items)

    counts = {k: 0 for k in KN_STATES}
    for it in all_items:
        counts[it['state']] = counts.get(it['state'], 0) + 1
    assert sum(counts.values()) == len(all_items), '五状态互斥计数之和必须等于考点总数'
    return {
        'ok': True,
        'total': len(all_items),
        'counts': counts,
        'books': books_meta,
        'items': all_items,
    }


def _infer_card_kind(folder, stem, meta, title):
    if meta.get('kind'):
        return meta['kind']
    combined = stem + ' ' + title
    if '动态演示' in combined or '交互演示' in combined:
        return '交互动态演示'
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


_ORIG_GRADE_MAP = [
    (12, '高三', ('高三', '十二年级', '12年级')),
    (11, '高二', ('高二', '十一年级', '11年级')),
    (10, '高一', ('高一', '十年级', '10年级')),
    (9, '九年级', ('九年级', '初三', '9年级')),
    (8, '八年级', ('八年级', '初二', '8年级')),
    (7, '七年级', ('七年级', '初一', '7年级')),
    (6, '六年级', ('六年级', '小六', '6年级', '六上', '六下')),
    (5, '五年级', ('五年级', '小五', '5年级', '五上', '五下')),
    (4, '四年级', ('四年级', '小四', '4年级', '四上', '四下')),
    (3, '三年级', ('三年级', '小三', '3年级', '三上', '三下')),
    (2, '二年级', ('二年级', '小二', '2年级', '二上', '二下')),
    (1, '一年级', ('一年级', '小一', '1年级', '一上', '一下')),
]
_ORIG_SUBJECTS = (
    '道德与法治', '思想政治', '语文', '数学', '英语',
    '物理', '化学', '生物', '历史', '地理', '政治', '科学',
)


def _sanitize_scope_dir(s):
    s = re.sub(r'[\x00-\x1f/\\<>:"|?*]+', '', str(s or '').strip())
    if s in ('', '.', '..'):
        return ''
    return s[:32]


def _extract_scope_from_text(text):
    s = str(text or '')
    grade = 0
    grade_label = ''
    for gnum, glbl, kws in _ORIG_GRADE_MAP:
        if any(k in s for k in kws):
            grade = gnum
            grade_label = glbl
            break
    volume = ''
    if '上册' in s or re.search(r'[一二三四五六七八九]上|初[一二三]上|高[一二三]上', s):
        volume = '上册'
    elif '下册' in s or re.search(r'[一二三四五六七八九]下|初[一二三]下|高[一二三]下', s):
        volume = '下册'
    elif '全册' in s or '全一册' in s or '必修' in s:
        volume = '全册'
    subject = ''
    for subj in _ORIG_SUBJECTS:
        if subj in s:
            subject = '生物' if subj == '生物学' else subj
            break
    if not subject and '生物学' in s:
        subject = '生物'
    full_vol = (grade_label + volume) if (grade_label and volume) else grade_label
    return {
        'grade': grade,
        'gradeLabel': grade_label,
        'volume': volume,
        'fullVolume': full_vol,
        'subject': subject,
    }


def _parse_original_scope(rel, name, sub_path=''):
    # 优先用子目录（原件/试卷/二年级上册/数学/...），缺项再用文件名补齐
    dir_meta = _extract_scope_from_text(sub_path)
    file_meta = _extract_scope_from_text(name)
    grade = dir_meta['grade'] or file_meta['grade']
    grade_label = dir_meta['gradeLabel'] or file_meta['gradeLabel']
    volume = dir_meta['volume'] or file_meta['volume']
    subject = dir_meta['subject'] or file_meta['subject']
    full_vol = (grade_label + volume) if (grade_label and volume) else grade_label
    return {
        'grade': grade,
        'gradeLabel': grade_label,
        'volume': volume,
        'fullVolume': full_vol,
        'subject': subject,
        'classified': bool(grade and subject),
    }


def scan_originals(study_root):
    orig_dir = os.path.join(study_root, '原件')
    cats = [('课本', '教材与电子课本'), ('试卷', '月考 / 期中 / 期末与单元卷'),
            ('错题', '作业与错题原图'), ('讲题原话', '讲题录音转写与原话')]
    groups = []
    for name, desc in cats:
        sub = os.path.join(orig_dir, name)
        items = []
        if os.path.isdir(sub):
            for dirpath, dirnames, filenames in os.walk(sub):
                dirnames[:] = sorted(d for d in dirnames if not d.startswith('.'))
                rel_dir = os.path.relpath(dirpath, sub)
                sub_path = '' if rel_dir == '.' else rel_dir.replace(os.sep, '/')
                for fn in sorted(filenames):
                    if fn.startswith('.') or fn.endswith('.uploading'):
                        continue
                    full = os.path.join(dirpath, fn)
                    if not os.path.isfile(full):
                        continue
                    ext = os.path.splitext(fn)[1].lower()
                    rel = '原件/' + name + ('/' + sub_path if sub_path else '') + '/' + fn
                    st = os.stat(full)
                    scope = _parse_original_scope(rel, fn, sub_path)
                    items.append({
                        'name': fn,
                        'rel': rel,
                        'subPath': sub_path,
                        'ext': ext.lstrip('.'),
                        'kind': kind_of(ext),
                        'size': st.st_size,
                        'sizeText': human_size(st.st_size),
                        'mtime': int(st.st_mtime * 1000),
                        'url': '/fs/' + urllib.parse.quote(rel),
                        'grade': scope['grade'],
                        'gradeLabel': scope['gradeLabel'],
                        'volume': scope['volume'],
                        'fullVolume': scope['fullVolume'],
                        'subject': scope['subject'],
                        'classified': scope['classified'],
                    })
        items.sort(key=lambda x: (0 if x['classified'] else 1, -x['mtime'], x['name']))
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
            if path == '/api/study/knowledge-net':
                return self._json(self.api_knowledge_net())
            if path == '/api/study/paper-bank':
                return self._json(self.api_paper_bank())
            if path == '/api/study/lesson-quiz':
                return self._json(self.api_lesson_quiz(qs))
            if path == '/api/study/card-state':
                return self._json(self.api_card_state_get(qs))
            if path == '/api/study/pending-receipts':
                return self._json(self.api_pending_receipts(qs))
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
        qs = urllib.parse.parse_qs(parsed.query)
        try:
            if path == '/api/study/upload-original':
                if not self._card_origin_allowed():
                    return self._err('来源不被允许', 403)
                return self._json(self.api_study_upload_original(qs))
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
            if path in ('/api/study/card-state', '/api/study/card-feedback', '/api/study/receipt-status', '/api/study/reclassify-original'):
                if not self._card_origin_allowed():
                    return self._err('来源不被允许', 403)
            if path == '/api/study/reclassify-original':
                return self._json(self.api_study_reclassify_original(body))
            if path == '/api/study/card-state':
                return self._json(self.api_card_state_save(body))
            if path == '/api/study/card-feedback':
                return self._json(self.api_card_feedback(body))
            if path == '/api/study/receipt-status':
                return self._json(self.api_receipt_status(body))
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
        if body.get('ensureDir') and rel in ('原件/课本', '原件/课本/用户上传', '原件/试卷'):
            os.makedirs(target, exist_ok=True)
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

    def end_headers(self):
        origin = self.headers.get('Origin') or ''
        if origin in ('http://127.0.0.1:8888', 'http://localhost:8888', 'null'):
            self.send_header('Access-Control-Allow-Origin', origin)
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type')
            self.send_header('Access-Control-Max-Age', '600')
            self.send_header('Vary', 'Origin')
        super().end_headers()

    def do_OPTIONS(self):
        origin = self.headers.get('Origin') or ''
        if origin and origin not in ('http://127.0.0.1:8888', 'http://localhost:8888', 'null'):
            self.send_response(403)
            self.end_headers()
            return
        self.send_response(204)
        self.end_headers()

    def _card_origin_allowed(self):
        origin = self.headers.get('Origin') or ''
        return origin in ('', 'http://127.0.0.1:8888', 'http://localhost:8888', 'null')

    def api_study_upload_original(self, qs):
        cat = ((qs.get('category') or [''])[0] or '').strip()
        raw_name = ((qs.get('filename') or [''])[0] or '').strip()
        raw_fv = _sanitize_scope_dir((qs.get('fullVolume') or [''])[0] or '')
        raw_subj = _sanitize_scope_dir((qs.get('subject') or [''])[0] or '')
        allowed_map = {
            '课本': (['原件', '课本'], {'.pdf', '.png', '.jpg', '.jpeg', '.webp', '.heic'}),
            '试卷': (['原件', '试卷'], {'.pdf', '.png', '.jpg', '.jpeg', '.webp', '.heic', '.doc', '.docx'}),
            '错题': (['原件', '错题'], {'.pdf', '.png', '.jpg', '.jpeg', '.webp', '.heic'}),
        }
        if cat not in allowed_map:
            raise ValueError('不支持的上传分类，只支持课本、试卷、错题')
        safe_name = os.path.basename(raw_name.replace('\\', '/')).strip()
        safe_name = re.sub(r'[\x00-\x1f<>:"|?*]+', '_', safe_name).lstrip('.')
        if not safe_name:
            raise ValueError('文件名不能为空')
        stem, ext = os.path.splitext(safe_name)
        ext_l = ext.lower()
        base_parts, allowed_exts = allowed_map[cat]
        if ext_l not in allowed_exts:
            raise ValueError('暂不支持该文件格式：%s' % (ext_l or '无后缀'))
        sub_parts = list(base_parts)
        if raw_fv and raw_subj:
            sub_parts.extend([raw_fv, raw_subj])
        elif raw_fv:
            sub_parts.append(raw_fv)
        elif raw_subj:
            sub_parts.append(raw_subj)
        elif cat == '课本':
            sub_parts.append('用户上传')
        try:
            length = int(self.headers.get('Content-Length', 0) or 0)
        except (TypeError, ValueError):
            length = 0
        if length <= 0:
            raise ValueError('文件内容为空')
        if length > 150 * 1024 * 1024:
            raise ValueError('单个文件不能超过 150 MB')
        sr = _study_root()
        target_dir = os.path.join(sr, *sub_parts)
        os.makedirs(target_dir, exist_ok=True)
        final_name = safe_name
        full_path = os.path.join(target_dir, final_name)
        idx = 2
        while os.path.exists(full_path):
            final_name = '%s-%d%s' % (stem, idx, ext)
            full_path = os.path.join(target_dir, final_name)
            idx += 1
        tmp_path = full_path + '.uploading'
        written = 0
        try:
            with open(tmp_path, 'wb') as out_f:
                remaining = length
                while remaining > 0:
                    chunk = self.rfile.read(min(65536, remaining))
                    if not chunk:
                        break
                    out_f.write(chunk)
                    written += len(chunk)
                    remaining -= len(chunk)
            if written != length:
                raise ValueError('上传未完整接收，请重试')
            os.replace(tmp_path, full_path)
        except Exception:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            raise
        rel = '/'.join(sub_parts + [final_name])
        sub_path = '/'.join(sub_parts[2:])
        scope = _parse_original_scope(rel, final_name, sub_path)
        append_log('上传原件', rel, '%s (%s)' % (cat, human_size(written)), 'ok')
        return {
            'ok': True,
            'category': cat,
            'name': final_name,
            'rel': rel,
            'subPath': sub_path,
            'absPath': full_path,
            'ext': ext_l.lstrip('.'),
            'kind': kind_of(ext_l),
            'size': written,
            'sizeText': human_size(written),
            'url': '/fs/' + urllib.parse.quote(rel),
            'grade': scope['grade'],
            'gradeLabel': scope['gradeLabel'],
            'volume': scope['volume'],
            'fullVolume': scope['fullVolume'],
            'subject': scope['subject'],
            'classified': scope['classified'],
        }

    def api_study_reclassify_original(self, body):
        rel = str(body.get('path') or '').strip().lstrip('/')
        raw_fv = _sanitize_scope_dir(body.get('fullVolume') or '')
        raw_subj = _sanitize_scope_dir(body.get('subject') or '')
        if not rel or not raw_fv or not raw_subj:
            raise ValueError('请同时选好年级册次和学科')
        parts = [p for p in rel.replace('\\', '/').split('/') if p]
        if len(parts) < 3 or parts[0] != '原件' or parts[1] not in ('课本', '试卷', '错题'):
            raise ValueError('只能归类 原件/课本、原件/试卷 或 原件/错题 下的文件')
        cat = parts[1]
        sr = os.path.realpath(_study_root())
        src_abs = os.path.realpath(os.path.join(sr, *parts))
        orig_cat_root = os.path.realpath(os.path.join(sr, '原件', cat))
        if not src_abs.startswith(orig_cat_root + os.sep) or not os.path.isfile(src_abs):
            raise FileNotFoundError('原文件不存在或不在允许范围内')
        fn = os.path.basename(src_abs)
        stem, ext = os.path.splitext(fn)
        target_dir = os.path.join(orig_cat_root, raw_fv, raw_subj)
        os.makedirs(target_dir, exist_ok=True)
        final_name = fn
        dst_abs = os.path.join(target_dir, final_name)
        if os.path.realpath(dst_abs) != src_abs:
            idx = 2
            while os.path.exists(dst_abs):
                final_name = '%s-%d%s' % (stem, idx, ext)
                dst_abs = os.path.join(target_dir, final_name)
                idx += 1
            old_dir = os.path.dirname(src_abs)
            os.replace(src_abs, dst_abs)
            # 若原空子目录不再含文件则顺手清理，不动 原件/<cat> 根目录
            cur_d = old_dir
            while cur_d.startswith(orig_cat_root + os.sep):
                try:
                    if not os.listdir(cur_d):
                        os.rmdir(cur_d)
                        cur_d = os.path.dirname(cur_d)
                    else:
                        break
                except OSError:
                    break
        new_rel = '原件/%s/%s/%s/%s' % (cat, raw_fv, raw_subj, final_name)
        sub_path = '%s/%s' % (raw_fv, raw_subj)
        scope = _parse_original_scope(new_rel, final_name, sub_path)
        append_log('归类原件', new_rel, '原路径：%s' % rel, 'ok')
        return {
            'ok': True,
            'oldRel': rel,
            'rel': new_rel,
            'name': final_name,
            'subPath': sub_path,
            'url': '/fs/' + urllib.parse.quote(new_rel),
            'grade': scope['grade'],
            'gradeLabel': scope['gradeLabel'],
            'volume': scope['volume'],
            'fullVolume': scope['fullVolume'],
            'subject': scope['subject'],
            'classified': scope['classified'],
        }

    def api_card_state_get(self, qs):
        sr = _study_root()
        lid = (qs.get('lessonId') or [''])[0]
        cid = (qs.get('cardId') or [''])[0]
        if not lid or not cid:
            return {'ok': False, 'state': None}
        _, sdir = _receipt_dirs(sr)
        fn = hashlib.md5((lid + '#' + cid).encode('utf-8')).hexdigest()[:20] + '.json'
        p = os.path.join(sdir, fn)
        if not os.path.isfile(p):
            return {'ok': True, 'state': None}
        try:
            data = json.loads(_read_utf8(p) or '{}')
            return {'ok': True, 'state': data.get('localState'), 'savedAt': data.get('savedAt'), 'feedbackText': data.get('feedbackText') or ''}
        except Exception:
            return {'ok': True, 'state': None}

    def api_card_state_save(self, body):
        sr = _study_root()
        lid = str(body.get('lessonId') or '')
        cid = str(body.get('cardId') or '')
        if not lid or not cid:
            raise ValueError('缺少课次或卡片标识')
        _, sdir = _receipt_dirs(sr)
        fn = hashlib.md5((lid + '#' + cid).encode('utf-8')).hexdigest()[:20] + '.json'
        p = os.path.join(sdir, fn)
        old = {}
        if os.path.isfile(p):
            try:
                old = json.loads(_read_utf8(p) or '{}')
            except Exception:
                old = {}
        now_s = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        hist = old.get('history') or []
        hist.append(now_s)
        payload = {
            'lessonId': lid, 'cardId': cid,
            'cardTitle': body.get('cardTitle') or '',
            'lessonInfo': body.get('lessonInfo') or {},
            'localState': body.get('localState') or {},
            'feedbackText': body.get('feedbackText') or '',
            'savedAt': now_s, 'history': hist[-50:],
        }
        tmp = p + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        os.replace(tmp, p)
        return {'ok': True, 'savedAt': now_s}

    def api_pending_receipts(self, qs=None):
        sr = _study_root()
        rdir, _ = _receipt_dirs(sr)
        include_all = bool(qs and ((qs.get('all') or [''])[0] in ('1', 'true', 'yes')))
        out = []
        for fn in os.listdir(rdir):
            if not fn.endswith('.json'):
                continue
            try:
                d = json.loads(_read_utf8(os.path.join(rdir, fn)) or '{}')
            except Exception:
                continue
            if not include_all and d.get('status') in ('已入档', '已忽略'):
                continue
            raw = d.get('feedbackText') or ''
            if not raw:
                continue
            prompt = (
                '$shiyuanskill 请按 references/page-spec.md 第五节「收到网页回传【学习卡完成反馈】怎么接球」核对下面这张网页学习卡的回执，'
                '先对照原卡标准答案验算，再静默更新掌握档位、错难点台账、自查清单和需要的课时进度备注；已经由本地工作台标过的课时步骤不必重复写。\n'
                '课本：%s\n课次：%s（%s，页码 %s）\n卡片：%s\n回执 ID：%s\n\n%s'
            ) % (
                d.get('bookTitle') or '（未注明，请按课名和学科核对课本结构）',
                d.get('lessonName') or '（请从卡片标题判断，不确定就问一句）',
                d.get('subject') or '', d.get('page') or '',
                d.get('cardTitle') or '', d.get('id') or '', raw,
            )
            if d.get('selfMarks'):
                sm_txt = '；'.join('%s题:%s' % (k, v) for k, v in (d['selfMarks'] or {}).items())
                prompt += '\n\n【页面自评标记】' + sm_txt
            snippet = re.sub(r'\s+', ' ', raw).strip()[:160]
            out.append({
                'id': d.get('id'), 'createdAt': d.get('createdAt'),
                'bookTitle': d.get('bookTitle') or '',
                'lessonName': d.get('lessonName'), 'subject': d.get('subject'),
                'page': d.get('page'), 'kind': d.get('kind'),
                'cardTitle': d.get('cardTitle'), 'stepMarked': bool(d.get('stepMarked')),
                'status': d.get('status'), 'snippet': snippet,
                'selfMarks': d.get('selfMarks') or {}, 'prompt': prompt,
            })
        out.sort(key=lambda x: x.get('createdAt') or '', reverse=True)
        return {'ok': True, 'items': out[:30]}

    def api_receipt_status(self, body):
        sr = _study_root()
        rdir, _ = _receipt_dirs(sr)
        rid = re.sub(r'[^a-zA-Z0-9_-]', '', str(body.get('id') or ''))
        st = str(body.get('status') or '已入档')
        if st not in ('已入档', '已忽略'):
            raise ValueError('无效的回执状态')
        p = os.path.join(rdir, rid + '.json')
        if not os.path.isfile(p):
            raise ValueError('找不到这条回执')
        d = json.loads(_read_utf8(p) or '{}')
        d['status'] = st
        d['statusAt'] = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        with open(p, 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        _append_receipt_md(sr, ['> 状态更新：回执 %s → %s（%s）' % (rid, st, d['statusAt'])])
        return {'ok': True}

    def api_card_feedback(self, body):
        sr = _study_root()
        action = str(body.get('action') or 'complete')
        if action not in ('complete', 'paste'):
            raise ValueError('无效的提交类型')
        if not self._card_origin_allowed():
            return {'ok': False, 'error': '来源不被允许'}
        fb_text = str(body.get('feedbackText') or '').strip()
        if not fb_text:
            raise ValueError('回执内容为空')
        lesson_name = str(body.get('lessonName') or '').strip()
        subject = str(body.get('subject') or '').strip() or '数学'
        page = str(body.get('page') or '').strip()
        kind = str(body.get('kind') or '').strip()
        card_title = str(body.get('cardTitle') or '').strip()
        if lesson_name.startswith('【学习卡完成反馈】'):
            lesson_name = ''

        # parse header of pasted feedback if lesson missing
        if not lesson_name and fb_text.startswith('【学习卡完成反馈】'):
            card_title = card_title or fb_text.splitlines()[0].split('｜', 1)[-1].strip()

        backup_study_files(sr, ['档案/课时进度.md', '档案/学习回执.md'])
        step_key = _step_for_kind(kind, card_title, str(body.get('folder') or '')) if action == 'complete' else None
        step_marked = False
        status_note = ''
        now_s = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        note_summary = '网页回执：' + (card_title or kind or '学习卡')[:20]
        cb_m = re.search(r'自评已勾（(\d+/\d+)）', fb_text)
        if cb_m:
            note_summary += ' 自评勾了 ' + cb_m.group(1)

        if step_key and lesson_name:
            # Save draft-state too so answers persist on disk
            lid = str(body.get('lessonId') or ('%s|%s|%s' % (body.get('bookTitle') or '', lesson_name, page)))
            cid = str(body.get('cardId') or hashlib.md5(card_title.encode('utf-8')).hexdigest()[:10])
            self.api_card_state_save({
                'lessonId': lid, 'cardId': cid, 'cardTitle': card_title,
                'lessonInfo': body.get('lessonInfo') or {},
                'localState': body.get('localState') or {}, 'feedbackText': fb_text,
            })
            res = update_lesson_step(sr, lesson_name, step_key, 'done', subject=subject, page=page, note_append=note_summary)
            step_marked = bool(res and res.get('ok'))
            col_cn = {'preview': '预习', 'learn': '学课', 'drill': '练习'}[step_key]
            status_note = '已标记《%s》%s格完成；掌握档位/错题台账待 AI 核对' % (lesson_name, col_cn)
        else:
            status_note = '已存入本地学习回执；掌握档位/错题台账与进度待 AI 核对'

        rdir, _ = _receipt_dirs(sr)
        rid = 'r_' + datetime.datetime.now().strftime('%m%d%H%M%S') + '_' + uuid.uuid4().hex[:4]
        rec = {
            'id': rid, 'createdAt': now_s, 'action': action,
            'cardId': body.get('cardId') or '', 'cardTitle': card_title,
            'kind': kind, 'bookTitle': body.get('bookTitle') or '',
            'lessonName': lesson_name, 'subject': subject, 'page': page,
            'feedbackText': fb_text, 'localState': body.get('localState') or {},
            'selfMarks': body.get('selfMarks') or {},
            'stepMarked': step_marked, 'status': '待 AI 核对',
        }
        with open(os.path.join(rdir, rid + '.json'), 'w', encoding='utf-8') as f:
            json.dump(rec, f, ensure_ascii=False, indent=1)

        md_lines = [
            '## 回执 %s · %s' % (rid, now_s),
            '- 动作：%s（%s）' % ('完成本卡并更新' if action == 'complete' else '粘贴回执入库', kind or '学习卡'),
            '- 课本 / 课次：%s / %s（%s，%s）' % (rec['bookTitle'] or '未注明', lesson_name or '未指定', subject, page or '无页码'),
            '- 状态：%s' % status_note,
        ]
        if cb_m:
            md_lines.append('- 自评勾选：%s' % cb_m.group(1))
        if body.get('selfMarks'):
            sm_txt = '；'.join('%s题:%s' % (k, v) for k, v in (body['selfMarks'] or {}).items())
            md_lines.append('- 课内练习自评：%s' % sm_txt)
        md_lines.append('- 原始回执：')
        for ln in fb_text.splitlines()[:80]:
            md_lines.append('  > ' + ln)
        _append_receipt_md(sr, md_lines)
        append_log('卡片回执入库', rid, status_note, 'ok')
        return {'ok': True, 'id': rid, 'stepMarked': step_marked, 'statusText': status_note}

    def api_knowledge_net(self):
        return build_knowledge_net(_study_root())

    def api_paper_bank(self):
        return build_paper_bank(_study_root())

    def api_lesson_quiz(self, qs):
        sr = _study_root()
        lid = (qs.get('lessonId') or [''])[0]
        tbs = parse_textbooks(sr, parse_progress(sr))
        target = None
        tb_title = ''
        for tb in tbs:
            for u in tb['units']:
                for l in u['lessons']:
                    if l.get('lessonId') == lid:
                        target = (tb, u, l)
                        break
                if target:
                    break
            if target:
                break
        if not target:
            raise ValueError('找不到对应课次')
        tb, u, l = target
        outputs = match_outputs_to_lessons(tbs, scan_outputs(sr))
        cards = []
        for o in outputs:
            m = o.get('lessonMatch')
            ok_m = bool(m and m['lessonId'] == lid)
            if not ok_m and not any(x.get('lessonMatch') for x in outputs):
                ok_m = l['name'] in (o.get('title') or '')
            if ok_m and o.get('files', {}).get('md'):
                cards.append(o)
        questions = []
        sources = []
        for o in cards[:4]:
            raw = _read_utf8(os.path.join(sr, o['files']['md']['rel']))
            qs_part = extract_quiz_from_md(raw, limit=8 - len(questions))
            for q in qs_part:
                q['sourceTitle'] = o['title']
                questions.append(q)
                if o['title'] not in sources:
                    sources.append(o['title'])
            if len(questions) >= 8:
                break
        return {
            'ok': True,
            'lesson': {'name': l['name'], 'topic': l.get('topic') or '', 'keyPoint': l.get('keyPoint') or '',
                       'method': l.get('method') or '', 'confuse': l.get('confuse') or '', 'page': l.get('page') or '',
                       'lessonId': lid, 'bookTitle': tb['title'], 'subject': _book_subject_from_title(tb['title'])},
            'questions': questions, 'sources': sources,
        }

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
        match_outputs_to_lessons(textbooks, outputs)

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
        match_outputs_to_lessons(parse_textbooks(sr, parse_progress(sr)), outputs)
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
        session_logs = parse_session_logs(sr)
        overview = parse_study_overview(sr)
        return {'ok': True, 'textbooks': textbooks, 'progress': progress,
                'mastery': mastery, 'checklist': checklist, 'student': student,
                'scores': scores, 'sessionLogs': session_logs, 'overview': overview}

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
            os.path.expanduser('~/.agents/skills'),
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
                    make_item('试卷分析', '防误读核对题面、同知识点对错边界对比、蒙对题排雷与先补哪 1 到 2 项，得分自动记入测验记录',
                              'shiyuanskill/references/exam.md',
                              '$shiyuanskill 帮我分析这张考试卷，找出对错边界、蒙对盲区与最先需要解决的问题', True, '', ['step1']),
                    make_item('日常作业核对', '拍一页写完的作业出极简表格核对，糊字先确认，空白作业拒给答案',
                              'shiyuanskill/references/homework.md',
                              '$shiyuanskill 帮我核对一下这页刚写完的作业，挑最值得弄懂的 1 到 2 道题', True, '', ['step1']),
                    make_item('单元摸底自测', '没有错题记录时出 5 道梯度题一测建档，快速定位薄弱点',
                              'shiyuanskill/references/drill.md',
                              '$shiyuanskill 帮我出 5 道单元摸底题，测一下这一单元的掌握情况', True, '', ['step1']),
                    make_item('阶段复盘自检', '1 分钟 4 行客观做题实况卡，看清实际做了什么、哪些已独立掌握、接下来优先练哪 1 件事',
                              'shiyuanskill/references/case-schema.md',
                              '$shiyuanskill 帮我做一次阶段复盘自检，看看我今天或这周实际学得怎么样，接下来优先练哪一件事？', True, '', ['step1', 'step5']),
                    make_item('考前避坑', '把平时反复做错的地方浓缩成 1 页 A4 动笔前自查清单',
                              'shiyuanskill/references/case-schema.md',
                              '$shiyuanskill 把我平时反复做错的地方整理成一页考前避坑自查卡', True, '', ['step1', 'step5']),
                ],
            },
            {
                'id': 'learning',
                'name': '辅导与日常学习',
                'sub': '针对诊断出的薄弱点，一问一答带着自己想明白、用费曼反讲和变式题练扎实',
                'items': [
                    make_item('错题与难题辅导', '五步一问一答带着自己想明白，前三步不直接给答案，做完配同类变式检验并自动存简报',
                              'shiyuanskill/references/tutor.md',
                              '$shiyuanskill 这道题我没弄懂，别直接告诉我答案，一步一步带着我想明白', True, '', ['step3']),
                    make_item('课前预习卡', '拍课本这一节，出不翻书也能自己读懂的双面 A4 预习学案',
                              'shiyuanskill/references/preview.md',
                              '$shiyuanskill 明天要学这一节，帮我做一张不翻课本也能看懂的课前预习卡', False, '', ['step2']),
                    make_item('课程学习与费曼反讲', '七步讲透一节新课（含四象限与渐隐题）+ 用自己的话费曼反讲验收，也可出整章总复习卡',
                              'shiyuanskill/references/learn.md',
                              '$shiyuanskill 这节课没听懂，请结合示范和讲义帮我把这一课讲透，最后让我用自己的话反讲一遍来检验', False, '', ['step2']),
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
                'sub': '真题库下载抽题、练习单与字帖生成、课本准备、卡片规范与 Skill 一键更新',
                'items': [
                    make_item('开源 K12 真题库下载与抽题', '按学段/学科下载结构化真题库（33 包共 22,461 题，含高考真题、竞赛与同步知识点题），支持本地按年级册次和知识点秒级抽题与组卷',
                              'study-question-bank/SKILL.md',
                              '$study-question-bank 帮我查看并下载当前学段学科的开源题库，方便制作阶段综合卷和按知识点练习', False, '工具 Skill', []),
                    make_item('练习单与生字字帖生成', '把语文词语表、英语单词表、课后写字表一键生成可打印 A4 田字格练习单、四线三格默写单与描红字帖',
                              'study-worksheet/SKILL.md',
                              '$study-worksheet 帮我把这份词语表或单词表生成可打印的 A4 练习单或描红字帖', False, '工具 Skill', ['step4']),
                    make_item('教材与课本准备', '归档课本照片/PDF 并查缺页糊页；缺书且为人教版时按需备选获取电子教材',
                              'study-material/SKILL.md',
                              '$study-material 帮我整理课本照片或查找对应年级的人教版电子课本', False, '配套 Skill', ['step2']),
                    make_item('电子课本批量下载', '从教材镜像直链按年级/科目/版本下载整本课本 PDF（平台原件、SHA-256 校验、断点续传），可接着轻解析目录进首页课次',
                              'study-textbook-download/SKILL.md',
                              '$study-textbook-download 帮我下载三年级语文、数学、英语的电子课本', False, '工具 Skill', []),
                    make_item('安全更新助手', '联网检查并安全更新仓库内全部 Skill（含国内镜像兜底），绝不动学习记录',
                              'shiyuanskill-update/SKILL.md',
                              '$shiyuanskill-update 检查并把 shiyuanskill 更新到最新版', False, '配套 Skill', []),
                    make_item('卡片规范与网页回传', '10 类白底可互动/可打印学习卡规范，以及网页回传结果自动批改回写个人档案',
                              'shiyuanskill/references/page-spec.md',
                              '$shiyuanskill 帮我核对这张学习卡的完成反馈并更新学习记录', False, '规范', []),
                ],
            },
        ]

        # 自动发现 shiyuanskill/skills/ 下新增的其他子 Skill，避免日后扩充时漏展示
        known_top = {'shiyuanskill', 'study-material', 'study-textbook-download', 'study-question-bank', 'shiyuanskill-update', 'study-worksheet', 'study-tool-builder'}
        if sbase and os.path.isdir(sbase):
            for name in sorted(os.listdir(sbase)):
                if name.startswith('.') or name in known_top:
                    continue
                skill_md = os.path.join(sbase, name, 'SKILL.md')
                if os.path.isfile(skill_md):
                    groups[-1]['items'].append(make_item(
                        name, '自动发现的扩展 Skill，点右侧复制提示词调用或查看规则',
                        f'{name}/SKILL.md', f'${name} ', False, '扩展 Skill'
                    ))

        # 扫描「工具/」目录下的单文件离线 HTML 与前端项目子目录（含 index.html）
        tools_dir = os.path.join(BASE, '工具')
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
        tools_dir = os.path.realpath(os.path.join(BASE, '工具'))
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
        tools_dir = os.path.realpath(os.path.join(BASE, '工具'))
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


def run_server(open_browser=True):
    ensure_dirs()
    if not os.path.exists(SETTINGS_FILE):
        write_json(SETTINGS_FILE, {'root': os.path.dirname(BASE)})
    httpd = ThreadingHTTPServer(('127.0.0.1', PORT), Handler)
    url = 'http://127.0.0.1:%d/' % PORT
    print('AI 学习个人助理已启动：%s' % url)
    print('根目录：%s' % load_settings()['root'])
    print('按 Ctrl+C 停止')
    if open_browser:
        try:
            subprocess.Popen(['open', url] if sys.platform == 'darwin' else ['xdg-open', url])
        except OSError:
            pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print('\n已停止')
    finally:
        httpd.server_close()


if __name__ == '__main__':
    run_server(open_browser='--no-browser' not in sys.argv)
