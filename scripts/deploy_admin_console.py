#!/usr/bin/env python3
"""管理后台正式发布：构建 → 打包 → 上传 → 落盘 → 同步后端文件 → 应用迁移 → 重启 → 冒烟。

此前这些步骤是手工 cp 进 release 的 site-packages，下次发版就被覆盖；本脚本把它固化成一条命令，
并在 --check 模式下只比对本地与服务器哈希（不改任何东西）。

用法：
    python scripts/deploy_admin_console.py --check
    python scripts/deploy_admin_console.py --dry-run
    python scripts/deploy_admin_console.py [--skip-build]
    python scripts/deploy_admin_console.py --rollback <stamp>

环境变量（都有默认值）：
    SHILIE_SSH_HOST           默认 shilie-tencent
    SHILIE_PREVIEW_RELEASE    默认 /opt/shilie/releases/preview-20261125-1745
    SHILIE_ADMIN_PROJECT      默认 <repo>/shilie/admin（管理后台源码在仓库内）
    SHILIE_PUBLIC_ORIGIN      默认 https://1.12.68.155:8771（冒烟用）
    ADMIN_BASIC_USER / ADMIN_BASIC_PASS   给了才做「带凭据 200」那一项冒烟
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WORKSPACE = REPO.parent

HOST = os.environ.get("SHILIE_SSH_HOST", "shilie-tencent")
RELEASE = os.environ.get("SHILIE_PREVIEW_RELEASE", "/opt/shilie/releases/preview-20261125-1745")
ADMIN_PROJECT = Path(os.environ.get("SHILIE_ADMIN_PROJECT", REPO / "shilie" / "admin"))
PUBLIC_ORIGIN = os.environ.get("SHILIE_PUBLIC_ORIGIN", "https://1.12.68.155:8771")
SMOKE_ORIGIN = os.environ.get("SHILIE_SMOKE_ORIGIN", "https://127.0.0.1:8771")
BACKEND_USER = os.environ.get("ADMIN_BASIC_USER", "")
BACKEND_PASS = os.environ.get("ADMIN_BASIC_PASS", "")

SITE_PACKAGES = f"{RELEASE}/.venv/lib/python3.10/site-packages/rag_tech_retriever"
STATIC_DIR = "/opt/shilie/static-admin"
BACKUP_ROOT = "/opt/shilie/static-backups"
SERVICE = "shilie-preview"
HEALTH_URL = "http://127.0.0.1:18771/health"
DB_ARGS = "-p 5433 -d shilie_full_20261125"
ROLE_SRC = "shilie_pvapp"
ROLE_DST = "shilie_app"

# 后台依赖的后端文件（相对 src/rag_tech_retriever）
BACKEND_FILES = (
    "api/routes/community.py",
    "api/main.py",
    "platform/community_migrations.py",
    "platform/community_admin_console.sql",
)
MIGRATION = "platform/community_admin_console.sql"


# ---------------------------------------------------------------- helpers


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def local_src(rel: str) -> Path:
    return REPO / "src" / "rag_tech_retriever" / rel


def run_local(cmd: list[str], *, cwd: Path | None = None, env: dict[str, str] | None = None) -> None:
    merged = os.environ.copy()
    if env:
        merged.update(env)
    proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None, env=merged, check=False)
    if proc.returncode != 0:
        raise SystemExit(f"命令失败（{proc.returncode}）: {' '.join(cmd)}")


def ssh(script: str, *, capture: bool = True) -> subprocess.CompletedProcess:
    data = script.replace("\r\n", "\n").encode("utf-8")
    proc = subprocess.run(
        ["ssh", "-o", "ConnectTimeout=20", HOST, "bash -s"],
        input=data,
        capture_output=capture,
        check=False,
    )
    if proc.returncode != 0:
        err = (proc.stderr or b"").decode("utf-8", "replace")
        out = (proc.stdout or b"").decode("utf-8", "replace") if proc.stdout else ""
        raise SystemExit(f"远程步骤失败（{proc.returncode}）:\n{out}\n{err}")
    return proc


def ssh_out(script: str) -> str:
    return ssh(script).stdout.decode("utf-8", "replace").strip()


def scp(local: Path, remote: str) -> None:
    proc = subprocess.run(["scp", "-o", "ConnectTimeout=20", str(local), f"{HOST}:{remote}"], check=False)
    if proc.returncode != 0:
        raise SystemExit(f"scp 失败: {local} -> {remote}")


def remote_sha(rel: str) -> str:
    out = ssh_out(f"sha256sum {SITE_PACKAGES}/{rel} 2>/dev/null | cut -d' ' -f1 || true")
    return out.strip()


# ---------------------------------------------------------------- build


def build_frontend(skip_build: bool) -> Path:
    dist = ADMIN_PROJECT / "dist"
    if skip_build:
        if not (dist / "index.html").exists():
            raise SystemExit(f"--skip-build 但 {dist}/index.html 不存在")
    else:
        if not ADMIN_PROJECT.exists():
            raise SystemExit(f"管理后台工程不存在: {ADMIN_PROJECT}（用 SHILIE_ADMIN_PROJECT 指定）")
        run_local(
            [shutil.which("npx") or "npx", "vite", "build", "--base=/admin/"],
            cwd=ADMIN_PROJECT,
            env={"VITE_PUBLIC_PATH": "/admin/"},
        )
    index = (dist / "index.html").read_text(encoding="utf-8")
    if "/admin/static/js/" not in index:
        raise SystemExit("构建产物资源前缀不是 /admin/：检查 VITE_PUBLIC_PATH 与 --base")
    return dist


def pack_dist(dist: Path, out_file: Path) -> None:
    with tarfile.open(out_file, "w:gz") as tar:
        for path in sorted(dist.rglob("*")):
            if path.is_file():
                tar.add(path, arcname=path.relative_to(dist).as_posix())


# ---------------------------------------------------------------- check


def cmd_check() -> int:
    rows: list[tuple[str, str, str, bool]] = []
    drift = 0
    for rel in BACKEND_FILES:
        local = sha256_file(local_src(rel))
        remote = remote_sha(rel)
        same = local == remote
        rows.append((rel, local[:12], remote[:12] or "(missing)", same))
        drift += 0 if same else 1

    local_index = sha256_file(ADMIN_PROJECT / "dist" / "index.html")
    remote_index = ssh_out(f"sha256sum {STATIC_DIR}/index.html 2>/dev/null | cut -d' ' -f1 || true")
    same = local_index == remote_index
    rows.append(("static-admin/index.html", local_index[:12], remote_index[:12] or "(missing)", same))
    drift += 0 if same else 1

    local_count = sum(1 for p in (ADMIN_PROJECT / "dist").rglob("*") if p.is_file())
    remote_count = int(ssh_out(f"find {STATIC_DIR} -type f | wc -l").strip() or 0)
    same_count = local_count == remote_count
    rows.append((f"static-admin 文件数 ({local_count} vs {remote_count})", "", "", same_count))
    drift += 0 if same_count else 1

    width = max(len(r[0]) for r in rows) + 2
    for name, a, b, same in rows:
        mark = "OK  " if same else "DRIFT"
        print(f"{mark}  {name:<{width}} local={a or '-':<14} remote={b or '-'}")
    print(f"\n漂移项: {drift}")
    return 1 if drift else 0


# ---------------------------------------------------------------- deploy


def cmd_deploy(skip_build: bool, dry_run: bool) -> int:
    dist = build_frontend(skip_build or dry_run)
    changed = [rel for rel in BACKEND_FILES if sha256_file(local_src(rel)) != remote_sha(rel)]
    if dry_run:
        print(f"[dry-run] dist={dist}（{sum(1 for p in dist.rglob('*') if p.is_file())} 文件）")
        print(f"[dry-run] 需要同步的后端文件: {changed or '无'}")
        print("[dry-run] 接下来会: 上传 → 备份旧静态目录 → 原子替换 → 备份并覆盖后端文件 → 应用迁移 → 重启 → 冒烟")
        return 0

    stamp = time.strftime("%Y%m%d%H%M%S")
    tmpdir = Path(tempfile.mkdtemp(prefix="shilie-admin-deploy-"))
    tgz = tmpdir / "admin-dist.tgz"
    pack_dist(dist, tgz)
    print(f"[1/6] 产物 {tgz.stat().st_size / 1024:.0f} KB（{stamp}）")
    scp(tgz, "/tmp/shilie-admin-dist.tgz")
    print("[2/6] 上传 dist 完成")

    # 后端文件先落到 /tmp，再由远端脚本按哈希决定是否覆盖
    be_stage = tmpdir / "be"
    for rel in changed:
        dst = be_stage / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(local_src(rel).read_bytes())
    if changed:
        for rel in changed:
            ssh_out(f"mkdir -p /tmp/shilie-be/{Path(rel).parent.as_posix()}")
            scp(be_stage / rel, f"/tmp/shilie-be/{rel}")
    print(f"[3/6] 上传后端文件 {len(changed)} 个: {changed or '无'}")

    migration_src = local_src(MIGRATION).read_text(encoding="utf-8")
    migration_b64 = base64.b64encode(migration_src.encode("utf-8")).decode("ascii")

    if changed:
        backend_loop = (
            "for rel in " + " ".join(changed) + "; do\n"
            f'  if [ -f "{SITE_PACKAGES}/$rel" ]; then\n'
            f'    mkdir -p "$BK/py-$STAMP/$(dirname "$rel")"\n'
            f'    cp -a "{SITE_PACKAGES}/$rel" "$BK/py-$STAMP/$rel"\n'
            "  fi\n"
            f'  mkdir -p "{SITE_PACKAGES}/$(dirname "$rel")"\n'
            f'  cp /tmp/shilie-be/$rel "{SITE_PACKAGES}/$rel"\n'
            "done\n"
        )
    else:
        backend_loop = 'echo "backend unchanged, skip sync"\n'

    script = f"""set -euo pipefail
STAMP={stamp}
BK={BACKUP_ROOT}
mkdir -p "$BK"
# --- 静态目录：备份 → 解包到新目录 → 原子换位 ---
if [ -d {STATIC_DIR} ]; then
  cp -a {STATIC_DIR} "$BK/admin-$STAMP"
fi
rm -rf {STATIC_DIR}.new
mkdir -p {STATIC_DIR}.new
tar -xzf /tmp/shilie-admin-dist.tgz -C {STATIC_DIR}.new
chown -R shilie:shilie {STATIC_DIR}.new
chmod 755 {STATIC_DIR}.new
rm -rf {STATIC_DIR}
mv {STATIC_DIR}.new {STATIC_DIR}
echo "static replaced: $(find {STATIC_DIR} -type f | wc -l) files"

# --- 后端文件：备份旧文件，再覆盖 ---
mkdir -p "$BK/py-$STAMP"
{backend_loop}echo "backend synced: {len(changed)} file(s)"

# --- 迁移（角色名按 tencent 口径替换）---
echo {migration_b64} | base64 -d > /tmp/shilie-mig.sql
sed 's/{ROLE_SRC}/{ROLE_DST}/g' /tmp/shilie-mig.sql > /tmp/shilie-mig.tencent.sql
sudo -u postgres psql -q {DB_ARGS} -v ON_ERROR_STOP=1 -f /tmp/shilie-mig.tencent.sql
echo "migration applied"

# --- 重启并等健康 ---
systemctl restart {SERVICE}
for i in $(seq 1 30); do
  code=$(curl -s -o /dev/null -w '%{{http_code}}' {HEALTH_URL} || true)
  if [ "$code" = "200" ]; then break; fi
  sleep 1
done
echo "health=$code"
"""
    out = ssh(script).stdout.decode("utf-8", "replace")
    for line in out.splitlines():
        print("      " + line)
    print("[4/6] 落盘、迁移、重启完成")

    # 冒烟
    failures: list[str] = []
    health = ssh_out(f"curl -s -o /dev/null -w '%{{http_code}}' {HEALTH_URL}")
    print(f"[5/6] 冒烟 health={health}")
    if health != "200":
        failures.append(f"health={health}")

    checks = ssh_out(
        f"curl -s -o /dev/null -w 'admin_noauth=%{{http_code}} ' -k {SMOKE_ORIGIN}/admin/index.html; "
        f"curl -s -o /dev/null -w 'old_path=%{{http_code}}' -k {SMOKE_ORIGIN}/static/vue/admin/index.html"
    )
    print(f"[5/6] {checks}")
    parts = dict(item.split("=") for item in checks.split() if "=" in item)
    if parts.get("admin_noauth") != "401":
        failures.append(f"admin_noauth={parts.get('admin_noauth')}（应 401）")
    if parts.get("old_path") != "404":
        failures.append(f"old_path={parts.get('old_path')}（应 404）")

    if BACKEND_USER and BACKEND_PASS:
        # basic auth 先于目录重定向：不带凭据时 /admin 也是 401，带凭据才是 301
        ok = ssh_out(
            f"curl -s -o /dev/null -w 'admin_with_auth=%{{http_code}} ' -k -u {BACKEND_USER}:{BACKEND_PASS} "
            f"{SMOKE_ORIGIN}/admin/index.html; "
            f"curl -s -o /dev/null -w 'admin_redirect=%{{http_code}}' -k -u {BACKEND_USER}:{BACKEND_PASS} "
            f"{SMOKE_ORIGIN}/admin"
        )
        print(f"[5/6] {ok}")
        auth_parts = dict(item.split("=") for item in ok.split() if "=" in item)
        if auth_parts.get("admin_with_auth") != "200":
            failures.append(f"admin_with_auth={auth_parts.get('admin_with_auth')}（应 200）")
        if auth_parts.get("admin_redirect") != "301":
            failures.append(f"admin_redirect={auth_parts.get('admin_redirect')}（应 301）")
    else:
        print("[5/6] 未提供 ADMIN_BASIC_USER/ADMIN_BASIC_PASS，跳过带凭据的 200/301 检查")

    if failures:
        print("\n冒烟失败: " + "; ".join(failures))
        print(f"回滚: python scripts/deploy_admin_console.py --rollback {stamp}")
        return 1
    print(f"[6/6] 冒烟通过。备份戳 {stamp}")
    return 0


# ---------------------------------------------------------------- rollback


def cmd_rollback(stamp: str) -> int:
    script = f"""set -euo pipefail
BK={BACKUP_ROOT}
if [ -d "$BK/admin-{stamp}" ]; then
  rm -rf {STATIC_DIR}
  cp -a "$BK/admin-{stamp}" {STATIC_DIR}
  chown -R shilie:shilie {STATIC_DIR}
  echo "static restored"
else
  echo "no static backup: $BK/admin-{stamp}" >&2
fi
if [ -d "$BK/py-{stamp}" ]; then
  cp -a "$BK/py-{stamp}/." "{SITE_PACKAGES}/"
  echo "backend files restored"
fi
systemctl restart {SERVICE}
for i in $(seq 1 30); do
  code=$(curl -s -o /dev/null -w '%{{http_code}}' {HEALTH_URL} || true)
  if [ "$code" = "200" ]; then break; fi
  sleep 1
done
echo "health=$code"
"""
    ssh(script)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="只比对本地与服务器哈希，不修改任何东西")
    parser.add_argument("--dry-run", action="store_true", help="只打印将要执行的动作")
    parser.add_argument("--skip-build", action="store_true", help="复用已有 dist")
    parser.add_argument("--rollback", metavar="STAMP", help="按备份戳回滚静态目录与后端文件")
    args = parser.parse_args()
    if args.check:
        return cmd_check()
    if args.rollback:
        return cmd_rollback(args.rollback)
    return cmd_deploy(args.skip_build, args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
