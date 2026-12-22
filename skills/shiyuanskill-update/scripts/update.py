#!/usr/bin/env python3
"""shiyuanSkill 安全更新脚本（零第三方依赖，跨平台）。

用法：
  python3 update.py check                          # 只检查版本，不动文件
  python3 update.py apply                          # 检查并更新（已是最新版则跳过）
  python3 update.py apply --force                  # 强制拉取并覆盖更新
  python3 update.py apply --dry-run                # 演练检查与路径，不写入
  python3 update.py apply --from-zip /path/to.zip  # 用本地下载好的压缩包离线更新

安全约束：
- 只更新 shiyuanskill、study-material、shiyuanskill-update 三个目录
- 绝不触碰 ~/.shiyuanskill/config.json、学习区目录或用户安装的其他 Skill
- 覆盖前先校验新包完整并备份旧目录，中途失败自动回滚
- 连不上官方 GitHub 时自动轮询国内常用加速镜像（也可通过环境变量指定自建镜像）
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

REPO_SLUG = "shiyuanecho/shiyuanskill"
BRANCH = "main"
MANAGED_SKILLS = (
    "shiyuanskill",
    "study-material",
    "study-worksheet",
    "study-tool-builder",
    "shiyuanskill-update",
)
REQUIRED_FILES = (
    ("shiyuanskill", "SKILL.md"),
    ("shiyuanskill", "version.json"),
    ("shiyuanskill", "references", "tutor.md"),
    ("shiyuanskill-update", "SKILL.md"),
    ("study-material", "SKILL.md"),
)

USER_AGENT = "shiyuanskill-updater/1.0"


def build_version_urls() -> list[tuple[str, str]]:
    urls: list[tuple[str, str]] = []
    custom = os.environ.get("SHIYUANSKILL_VERSION_URL", "").strip()
    if custom:
        urls.append(("自定义镜像", custom))
    urls.extend([
        (
            "GitHub 官方",
            f"https://raw.githubusercontent.com/{REPO_SLUG}/{BRANCH}/skills/shiyuanskill/version.json",
        ),
        (
            "ghfast 镜像",
            f"https://ghfast.top/https://raw.githubusercontent.com/{REPO_SLUG}/{BRANCH}/skills/shiyuanskill/version.json",
        ),
        (
            "kkgithub 镜像",
            f"https://kkgithub.com/{REPO_SLUG}/raw/{BRANCH}/skills/shiyuanskill/version.json",
        ),
    ])
    return urls


def build_zip_urls() -> list[tuple[str, str]]:
    urls: list[tuple[str, str]] = []
    custom = os.environ.get("SHIYUANSKILL_ZIP_URL", "").strip()
    if custom:
        urls.append(("自定义镜像", custom))
    urls.extend([
        (
            "GitHub 官方",
            f"https://github.com/{REPO_SLUG}/archive/refs/heads/{BRANCH}.zip",
        ),
        (
            "ghfast 镜像",
            f"https://ghfast.top/https://github.com/{REPO_SLUG}/archive/refs/heads/{BRANCH}.zip",
        ),
        (
            "kkgithub 镜像",
            f"https://kkgithub.com/{REPO_SLUG}/archive/refs/heads/{BRANCH}.zip",
        ),
    ])
    return urls


def build_git_urls() -> list[tuple[str, str]]:
    urls: list[tuple[str, str]] = []
    custom = os.environ.get("SHIYUANSKILL_GIT_URL", "").strip()
    if custom:
        urls.append(("自定义镜像", custom))
    urls.extend([
        ("GitHub 官方", f"https://github.com/{REPO_SLUG}.git"),
        ("gitclone 镜像", f"https://gitclone.com/github.com/{REPO_SLUG}.git"),
        ("kkgithub 镜像", f"https://kkgithub.com/{REPO_SLUG}.git"),
    ])
    return urls


def parse_version(ver: str) -> tuple[int, ...]:
    nums = []
    for part in str(ver).strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        nums.append(int(digits) if digits else 0)
    return tuple(nums or [0])


def read_version_file(path: Path) -> dict:
    if not path.is_file():
        return {"version": "0.0.0", "updated_at": "", "summary": ""}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {"version": "0.0.0", "updated_at": "", "summary": ""}


def run_git(repo_root: Path, args: list[str], timeout: int = 25) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(
        ["git", "-C", str(repo_root), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
    )


def detect_install() -> dict:
    script_real = Path(__file__).resolve()
    self_skill_dir = script_real.parents[1]
    skills_root = self_skill_dir.parent

    repo_root: Path | None = None
    for candidate in (skills_root, skills_root.parent):
        if (candidate / ".git").exists() and shutil.which("git"):
            proc = run_git(candidate, ["remote", "get-url", "origin"], timeout=5)
            if proc.returncode == 0 and "shiyuanskill" in proc.stdout.lower():
                repo_root = candidate
                break

    local_ver_path = skills_root / "shiyuanskill" / "version.json"
    local_info = read_version_file(local_ver_path)
    existing = [name for name in MANAGED_SKILLS if (skills_root / name).exists()]

    return {
        "mode": "git-repo" if repo_root else "local-skills",
        "repo_root": str(repo_root) if repo_root else None,
        "skills_root": str(skills_root),
        "existing_skills": existing,
        "local_version": local_info.get("version", "0.0.0"),
        "local_updated_at": local_info.get("updated_at", ""),
    }


def fetch_remote_version(timeout: int = 8) -> tuple[dict | None, str | None, list[str]]:
    errors: list[str] = []
    for label, url in build_version_urls():
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
            data = json.loads(raw)
            if isinstance(data, dict) and data.get("version"):
                return data, label, errors
            errors.append(f"{label}: 返回格式无效")
        except Exception as exc:
            errors.append(f"{label}: {type(exc).__name__}")
    return None, None, errors


def find_skills_container(extracted_root: Path) -> Path | None:
    """支持 GitHub 源码包（<repo>/skills/<skill>/）和独立分发包（直接包含 shiyuanskill/）。"""
    direct = extracted_root
    if (direct / "shiyuanskill" / "SKILL.md").is_file():
        return direct
    if (direct / "skills" / "shiyuanskill" / "SKILL.md").is_file():
        return direct / "skills"

    for child in sorted(extracted_root.iterdir()):
        if not child.is_dir():
            continue
        if (child / "skills" / "shiyuanskill" / "SKILL.md").is_file():
            return child / "skills"
        if (child / "shiyuanskill" / "SKILL.md").is_file():
            return child
    return None


def validate_staged_skills(skills_dir: Path) -> list[str]:
    missing: list[str] = []
    for parts in REQUIRED_FILES:
        if not (skills_dir.joinpath(*parts)).is_file():
            missing.append("/".join(parts))
    return missing


def extract_zip_safely(zip_path: Path, dest_dir: Path) -> None:
    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            target = (dest_dir / member.filename).resolve()
            if not str(target).startswith(str(dest_resolved) + os.sep) and target != dest_resolved:
                raise ValueError(f"压缩包包含不安全路径: {member.filename}")
        zf.extractall(dest_dir)


def fetch_staged_skills(tmp_dir: Path, from_zip: str | None = None, timeout: int = 25) -> tuple[Path | None, str | None, list[str]]:
    errors: list[str] = []

    if from_zip:
        zpath = Path(from_zip).expanduser().resolve()
        if not zpath.is_file():
            return None, None, [f"本地压缩包不存在: {zpath}"]
        extract_dir = tmp_dir / "extracted_local"
        extract_dir.mkdir(parents=True, exist_ok=True)
        try:
            extract_zip_safely(zpath, extract_dir)
            container = find_skills_container(extract_dir)
            if not container:
                return None, None, ["压缩包内未找到 shiyuanskill 目录"]
            missing = validate_staged_skills(container)
            if missing:
                return None, None, [f"压缩包缺少关键文件: {', '.join(missing)}"]
            return container, f"本地压缩包 ({zpath.name})", errors
        except Exception as exc:
            return None, None, [f"解压本地压缩包失败: {exc}"]

    # 通道 1：Python 直接下载源码压缩包（官方优先 + 国内镜像轮询）
    for idx, (label, url) in enumerate(build_zip_urls()):
        zpath = tmp_dir / f"bundle_{idx}.zip"
        extract_dir = tmp_dir / f"extracted_{idx}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
            if len(data) < 2048:
                errors.append(f"{label} ZIP: 下载内容过小")
                continue
            zpath.write_bytes(data)
            extract_dir.mkdir(parents=True, exist_ok=True)
            extract_zip_safely(zpath, extract_dir)
            container = find_skills_container(extract_dir)
            if not container:
                errors.append(f"{label} ZIP: 目录结构不完整")
                continue
            missing = validate_staged_skills(container)
            if missing:
                errors.append(f"{label} ZIP: 缺少 {', '.join(missing)}")
                continue
            return container, label, errors
        except Exception as exc:
            errors.append(f"{label} ZIP: {type(exc).__name__}")

    # 通道 2：如果本机装了 git，尝试用 git clone 兜底（兼容只在 git 里配了代理的电脑）
    if shutil.which("git"):
        for idx, (label, url) in enumerate(build_git_urls()):
            clone_dir = tmp_dir / f"clone_{idx}"
            try:
                env = os.environ.copy()
                env["GIT_TERMINAL_PROMPT"] = "0"
                proc = subprocess.run(
                    ["git", "clone", "--depth", "1", "--branch", BRANCH, url, str(clone_dir)],
                    capture_output=True,
                    text=True,
                    timeout=35,
                    env=env,
                )
                if proc.returncode != 0:
                    errors.append(f"{label} git clone: 失败")
                    continue
                container = find_skills_container(clone_dir)
                if not container:
                    errors.append(f"{label} git clone: 目录结构不完整")
                    continue
                missing = validate_staged_skills(container)
                if missing:
                    errors.append(f"{label} git clone: 缺少 {', '.join(missing)}")
                    continue
                return container, f"{label} (git clone)", errors
            except Exception as exc:
                errors.append(f"{label} git clone: {type(exc).__name__}")

    return None, None, errors


def should_ignore_copy(_src: str, names: list[str]) -> set[str]:
    ignored = set()
    for name in names:
        if name in (".DS_Store", "__pycache__") or name.endswith((".pyc", ".pyo", ".bak")) or ".bak-" in name:
            ignored.add(name)
    return ignored


def atomic_replace_skills(staged_skills: Path, target_root: Path, dry_run: bool = False) -> list[str]:
    updated: list[str] = []
    if dry_run:
        for name in MANAGED_SKILLS:
            if (staged_skills / name).is_dir():
                updated.append(name)
        return updated

    backup_root = Path(tempfile.mkdtemp(prefix="shiyuanskill-backup-"))
    moved_originals: list[tuple[Path, Path]] = []
    created_targets: list[Path] = []
    try:
        for name in MANAGED_SKILLS:
            src = staged_skills / name
            if not src.is_dir():
                continue
            dst = target_root / name
            # 若目标本身是符号链接，解析并更新真实目标，不破坏外层软链结构
            if dst.is_symlink():
                dst = dst.resolve()
            bak = backup_root / name
            if dst.exists():
                shutil.move(str(dst), str(bak))
                moved_originals.append((dst, bak))
            shutil.copytree(src, dst, ignore=should_ignore_copy)
            created_targets.append(dst)
            updated.append(name)
    except Exception:
        # 任何一步出错立刻回滚到旧版
        for created in created_targets:
            if created.exists():
                shutil.rmtree(created, ignore_errors=True)
        for orig_dst, bak in reversed(moved_originals):
            if bak.exists() and not orig_dst.exists():
                shutil.move(str(bak), str(orig_dst))
        shutil.rmtree(backup_root, ignore_errors=True)
        raise
    else:
        shutil.rmtree(backup_root, ignore_errors=True)
    return updated


def apply_git_repo_update(repo_root: Path, dry_run: bool = False) -> tuple[bool, str, str]:
    status = run_git(repo_root, ["status", "--porcelain"])
    if status.returncode != 0:
        return False, "", "无法读取本地仓库状态"
    if status.stdout.strip():
        return False, "", "本地仓库里有尚未保存的修改，为避免覆盖你的改动，已停止自动更新"

    if dry_run:
        return True, "Git 仓库（演练模式）", "本地仓库干净，可直接拉取更新"

    # 先试原配置的 origin
    pull = run_git(repo_root, ["pull", "--ff-only", "origin", BRANCH], timeout=30)
    if pull.returncode == 0:
        return True, "Git origin", "已通过 git pull 同步到最新版"

    # origin 拉取失败时，尝试镜像只读拉取（不改用户 origin 配置）
    for label, url in build_git_urls():
        fetch = run_git(repo_root, ["fetch", url, BRANCH], timeout=30)
        if fetch.returncode == 0:
            merge = run_git(repo_root, ["merge", "--ff-only", "FETCH_HEAD"], timeout=15)
            if merge.returncode == 0:
                return True, f"{label} (git fetch)", "已通过国内镜像同步到最新版"

    return False, "", "无法连接 GitHub 与备用镜像拉取更新，旧版本未受影响"


def output_result(payload: dict, as_json: bool) -> int:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(payload.get("message", ""))
    return 0 if payload.get("ok") else 1


def cmd_check(args: argparse.Namespace) -> int:
    info = detect_install()
    remote, source, errors = fetch_remote_version()
    if not remote:
        return output_result(
            {
                "ok": False,
                "status": "network_error",
                "install": info,
                "errors": errors,
                "message": (
                    f"当前本地版本：v{info['local_version']}。\n"
                    "暂时无法连接 GitHub 及备用镜像检查更新（旧版本不受影响）。"
                    "可以稍后再试，或直接用最新的 shiyuanskill.zip 本地更新。"
                ),
            },
            args.json,
        )

    local_v = info["local_version"]
    remote_v = str(remote.get("version", "0.0.0"))
    has_update = parse_version(remote_v) > parse_version(local_v)
    summary = str(remote.get("summary", "")).strip()

    if has_update:
        msg = (
            f"发现新版本：v{local_v} -> v{remote_v}（检查来源：{source}）。\n"
            f"更新说明：{summary or '包含常规优化与修复'}。\n"
            f"当前安装方式：{info['mode']}，路径：{info['skills_root']}。"
        )
    else:
        msg = (
            f"当前已是最新版（v{local_v}，检查来源：{source}），无需更新。\n"
            f"当前安装方式：{info['mode']}，路径：{info['skills_root']}。"
        )

    return output_result(
        {
            "ok": True,
            "status": "update_available" if has_update else "up_to_date",
            "has_update": has_update,
            "source": source,
            "local_version": local_v,
            "remote_version": remote_v,
            "summary": summary,
            "install": info,
            "message": msg,
        },
        args.json,
    )


def cmd_apply(args: argparse.Namespace) -> int:
    info = detect_install()
    local_v = info["local_version"]
    remote_v = ""
    summary = ""

    if not args.from_zip:
        remote, _source, _errors = fetch_remote_version()
        if remote:
            remote_v = str(remote.get("version", ""))
            summary = str(remote.get("summary", "")).strip()
            if not args.force and parse_version(remote_v) <= parse_version(local_v):
                return output_result(
                    {
                        "ok": True,
                        "status": "up_to_date",
                        "local_version": local_v,
                        "remote_version": remote_v,
                        "install": info,
                        "message": f"你的 shiyuanskill 已经是最新版（v{local_v}），暂时不用更新。",
                    },
                    args.json,
                )

    if info["mode"] == "git-repo" and not args.from_zip:
        repo_root = Path(info["repo_root"])
        ok, source, detail = apply_git_repo_update(repo_root, dry_run=args.dry_run)
        if not ok:
            return output_result(
                {
                    "ok": False,
                    "status": "git_failed",
                    "install": info,
                    "message": f"更新未完成：{detail}。",
                },
                args.json,
            )
        new_info = detect_install()
        new_v = new_info["local_version"]
        new_meta = read_version_file(Path(new_info["skills_root"]) / "shiyuanskill" / "version.json")
        summary = summary or str(new_meta.get("summary", "")).strip()
        prefix = "[演练] " if args.dry_run else ""
        return output_result(
            {
                "ok": True,
                "status": "updated" if not args.dry_run else "dry_run_ok",
                "source": source,
                "old_version": local_v,
                "new_version": new_v,
                "summary": summary,
                "install": new_info,
                "message": (
                    f"{prefix}shiyuanskill 已通过 {source} 更新完成（v{local_v} -> v{new_v}）。"
                    f"{('更新内容：' + summary + '。') if summary else ''}"
                    "学习者的学习区文件、错题记录和配置都原封不动，新开一次对话即可生效。"
                ),
            },
            args.json,
        )

    with tempfile.TemporaryDirectory(prefix="shiyuanskill-update-") as tmp_str:
        tmp_dir = Path(tmp_str)
        staged, source, errors = fetch_staged_skills(tmp_dir, from_zip=args.from_zip)
        if not staged:
            return output_result(
                {
                    "ok": False,
                    "status": "download_failed",
                    "install": info,
                    "errors": errors,
                    "message": (
                        "更新未完成：暂时无法从 GitHub 及备用镜像拉取新版本。"
                        "你原来的旧版本和学习者的学习记录都没有受任何影响。"
                        "可以稍后再试，或拿到最新的 shiyuanskill.zip 后用离线压缩包更新。"
                    ),
                },
                args.json,
            )

        new_meta = read_version_file(staged / "shiyuanskill" / "version.json")
        new_v = str(new_meta.get("version", remote_v or local_v))
        summary = summary or str(new_meta.get("summary", "")).strip()

        if args.from_zip and not args.force and parse_version(new_v) < parse_version(local_v):
            return output_result(
                {
                    "ok": False,
                    "status": "older_bundle",
                    "local_version": local_v,
                    "bundle_version": new_v,
                    "message": (
                        f"停止更新：这个压缩包的版本（v{new_v}）比你当前版本（v{local_v}）更旧，"
                        "已保留现有版本不动（如确实要降级，请加 --force）。"
                    ),
                },
                args.json,
            )

        target_root = Path(info["skills_root"])
        try:
            updated_skills = atomic_replace_skills(staged, target_root, dry_run=args.dry_run)
        except Exception as exc:
            return output_result(
                {
                    "ok": False,
                    "status": "replace_failed",
                    "error": str(exc),
                    "install": info,
                    "message": (
                        f"替换文件时出现异常（{type(exc).__name__}），已自动回滚到原版本，"
                        "旧版和学习者学习记录均未受损。"
                    ),
                },
                args.json,
            )

        prefix = "[演练] " if args.dry_run else ""
        return output_result(
            {
                "ok": True,
                "status": "updated" if not args.dry_run else "dry_run_ok",
                "source": source,
                "old_version": local_v,
                "new_version": new_v,
                "updated_skills": updated_skills,
                "summary": summary,
                "install": info,
                "message": (
                    f"{prefix}shiyuanskill 已通过 {source} 更新完成（v{local_v} -> v{new_v}），"
                    f"已同步模块：{', '.join(updated_skills)}。"
                    f"{('更新内容：' + summary + '。') if summary else ''}"
                    "学习者的学习区文件、错题记录和配置都原封不动，新开一次对话即可生效。"
                ),
            },
            args.json,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="shiyuanSkill 安全更新工具")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_check = sub.add_parser("check", help="检查是否有新版本（只读）")
    p_check.add_argument("--json", action="store_true", help="输出 JSON 格式")
    p_check.set_defaults(func=cmd_check)

    p_apply = sub.add_parser("apply", help="执行安全更新")
    p_apply.add_argument("--force", action="store_true", help="即使版本相同也强制刷新")
    p_apply.add_argument("--dry-run", action="store_true", help="只演练不写入")
    p_apply.add_argument("--from-zip", help="使用本地 shiyuanskill.zip 离线更新")
    p_apply.add_argument("--json", action="store_true", help="输出 JSON 格式")
    p_apply.set_defaults(func=cmd_apply)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
