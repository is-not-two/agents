#!/usr/bin/env python3
"""QA 资产归档：把被 .gitignore 忽略、只存在于本机的测试与验收脚本打成可恢复的 tar.gz。

背景：仓库 .gitignore 忽略了 /tests/，而 tests/ 有 139 个测试文件；output/ 下的验收脚本
同样是本机资产。换机器、清盘或误删就没有了。本脚本用标准库打包并生成 MANIFEST.json
与 .sha256，提供 --restore 实测恢复。

用法：
    python scripts/qa_archive.py create [--out DIR] [--root DIR]
    python scripts/qa_archive.py list
    python scripts/qa_archive.py verify <archive.tar.gz>
    python scripts/qa_archive.py restore <archive.tar.gz> <dest>

默认输出到 <repo>/../_qa-archives/（与仓库同级，不随仓库被清理）。
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import tarfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WORKSPACE = REPO.parent

# 相对仓库根的路径（tests/、docs/authz/、scripts/）与相对工作区的路径（output/）。
# 归档要能独立恢复后直接 collect：除 tests/ 外还带测试读取的上下文
# （src、shilie 前端源码、config、docs、scripts、pyproject）。
REPO_SOURCES = (
    "tests",
    "docs",
    "scripts",
    "config",
    "src",
    "shilie",
    "output/community-vue",
    "pyproject.toml",
    "requirements.txt",
)
WORKSPACE_SOURCES = (
    ("output/pure-admin", ("*.mjs",), False),
    ("output/web/admin-formalize-20261208", ("*.mjs", "*.sql", "*.sh", "*.md", "*.txt"), False),
    ("output/web/admin-formalize-20261208/final", ("*.jpg",), False),
    ("output/deployment/migrate-tencent-1.12.68.155", ("verify-*.py",), False),
)

SKIP_DIRS = {"__pycache__", ".pytest_cache", "node_modules", ".venv", ".git", "dist", ".husky"}
SKIP_SUFFIX = {".pyc", ".pyo"}


def _iter_files(base: Path, patterns: tuple[str, ...] | None = None, recursive: bool = True):
    if not base.exists():
        return
    if base.is_file():
        yield base
        return
    for pattern in patterns or ("*",):
        it = base.rglob(pattern) if recursive else base.glob(pattern)
        for path in sorted(it):
            if not path.is_file():
                continue
            parts = set(path.parts)
            if parts & SKIP_DIRS:
                continue
            if path.suffix in SKIP_SUFFIX:
                continue
            yield path


def _collect() -> list[tuple[Path, str]]:
    """返回 (绝对路径, 归档内相对路径)。归档布局：tests/...、docs/...、scripts/...、output/..."""
    items: list[tuple[Path, str]] = []
    for rel in REPO_SOURCES:
        base = REPO / rel
        if base.is_dir():
            for path in _iter_files(base):
                items.append((path, path.relative_to(REPO).as_posix()))
        elif base.is_file():
            items.append((base, base.relative_to(REPO).as_posix()))
    for rel, patterns, recursive in WORKSPACE_SOURCES:
        base = WORKSPACE / rel
        for path in _iter_files(base, patterns, recursive):
            items.append((path, path.relative_to(WORKSPACE).as_posix()))
    # 去重并保持稳定顺序
    seen: set[str] = set()
    unique: list[tuple[Path, str]] = []
    for path, arc in sorted(items, key=lambda x: x[1]):
        if arc in seen:
            continue
        seen.add(arc)
        unique.append((path, arc))
    return unique


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def create(out_dir: Path) -> Path:
    items = _collect()
    if not items:
        raise SystemExit("没有可归档的文件：确认仓库与 output 目录存在")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    archive = out_dir / f"shilie-qa-{stamp}.tar.gz"
    manifest = {
        "created_at": stamp,
        "repo": str(REPO),
        "workspace": str(WORKSPACE),
        "files": [
            {"path": arc, "sha256": _sha256(path), "size": path.stat().st_size}
            for path, arc in items
        ],
    }
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
    with tarfile.open(archive, "w:gz") as tar:
        for path, arc in items:
            tar.add(path, arcname=arc, recursive=False)
        info = tarfile.TarInfo("MANIFEST.json")
        info.size = len(manifest_bytes)
        info.mtime = int(time.time())
        tar.addfile(info, io.BytesIO(manifest_bytes))
    digest = _sha256(archive)
    (archive.with_suffix(archive.suffix + ".sha256")).write_text(
        f"{digest}  {archive.name}\n", encoding="utf-8"
    )
    total = sum(f["size"] for f in manifest["files"])
    print(f"归档完成: {archive}")
    print(f"文件 {len(items)} 个，原始 {total / 1024:.0f} KB，压缩后 {archive.stat().st_size / 1024:.0f} KB")
    print(f"sha256: {digest}")
    return archive


def verify(archive: Path) -> None:
    sidecar = archive.with_suffix(archive.suffix + ".sha256")
    if sidecar.exists():
        expected = sidecar.read_text(encoding="utf-8").split()[0]
        actual = _sha256(archive)
        if expected != actual:
            raise SystemExit(f"归档 sha256 不匹配: {actual} != {expected}")
    with tarfile.open(archive, "r:gz") as tar:
        names = set(tar.getnames())
        if "MANIFEST.json" not in names:
            raise SystemExit("归档里没有 MANIFEST.json")
        manifest = json.loads(tar.extractfile("MANIFEST.json").read().decode("utf-8"))
        missing = [f["path"] for f in manifest["files"] if f["path"] not in names]
        if missing:
            raise SystemExit(f"归档缺少文件: {missing[:5]} …共 {len(missing)} 个")
        bad: list[str] = []
        for entry in manifest["files"]:
            data = tar.extractfile(entry["path"]).read()
            if hashlib.sha256(data).hexdigest() != entry["sha256"]:
                bad.append(entry["path"])
        if bad:
            raise SystemExit(f"内容哈希不匹配: {bad[:5]} …共 {len(bad)} 个")
    print(f"校验通过: {archive.name}，{len(manifest['files'])} 个文件全部一致")


def restore(archive: Path, dest: Path) -> None:
    verify(archive)
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar.getmembers():
            target = (dest / member.name).resolve()
            if not str(target).startswith(str(dest.resolve())):
                raise SystemExit(f"归档路径越界: {member.name}")
        try:
            tar.extractall(dest, filter="data")
        except TypeError:  # Python < 3.12 没有 filter 参数
            tar.extractall(dest)
    print(f"恢复完成: {dest}")


def list_sources() -> None:
    for path, arc in _collect():
        print(f"{path.stat().st_size:>9}  {arc}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_create = sub.add_parser("create")
    p_create.add_argument("--out", type=Path, default=WORKSPACE / "_qa-archives")
    sub.add_parser("list")
    p_verify = sub.add_parser("verify")
    p_verify.add_argument("archive", type=Path)
    p_restore = sub.add_parser("restore")
    p_restore.add_argument("archive", type=Path)
    p_restore.add_argument("dest", type=Path)
    args = parser.parse_args()
    if args.cmd == "create":
        create(args.out)
    elif args.cmd == "list":
        list_sources()
    elif args.cmd == "verify":
        verify(args.archive)
    elif args.cmd == "restore":
        restore(args.archive, args.dest)


if __name__ == "__main__":
    main()
