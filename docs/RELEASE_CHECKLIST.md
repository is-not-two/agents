# 发布清单 · 管理后台（8771 preview）

> 适用：`shilie/admin/`（管理后台 SPA）与其依赖的后端文件（`api/routes/community.py`、`api/main.py`、
> `platform/community_migrations.py`、`platform/community_admin_console.sql`）发布到 8771。
> 正式 8770 不在本清单范围。

## 0. 事实与约定

| 项 | 值 |
|---|---|
| 后台源码（唯一事实源） | `shilie/admin/`（Vue3 + Vite，基于 vue-pure-admin-thin） |
| 后端文件落点 | `<release>/.venv/.../rag_tech_retriever/`（`SHILIE_PREVIEW_RELEASE`，默认 `preview-20261125-1745`） |
| 静态产物落点 | `/opt/shilie/static-admin/`（nginx `location ^~ /admin`，basic auth） |
| 访问地址 | `https://1.12.68.155:8771/admin/index.html` |
| 发布脚本 | `scripts/deploy_admin_console.py` |
| QA 归档 | `scripts/qa_archive.py` → `../_qa-archives/` |
| 备份目录 | `/opt/shilie/static-backups/admin-<stamp>`、`/opt/shilie/static-backups/py-<stamp>` |

本机依赖：仓库 `.venv`（pytest/ruff/httpx）、Node + `npx vite`、ssh 别名 `shilie-tencent`。
构建需要 `shilie/admin/node_modules`；本机它是指向 `output/pure-admin/node_modules` 的目录联接（junction），
不进仓库（`.gitignore` 的 `node_modules/` 已覆盖）。

## 1. 发布前（本机）

- [ ] `git status --short` 看过，知道这次带上了哪些改动（**不代提交**，提交由你决定）。
- [ ] `ruff check` 干净：`.venv\Scripts\python.exe -m ruff check src scripts`。
- [ ] 相关测试本机可收集：`.venv\Scripts\python.exe -m pytest tests/test_admin_console.py --collect-only -q`。
- [ ] 归档一次 QA 资产：`.venv\Scripts\python.exe scripts/qa_archive.py create`（大改后必跑；会生成 `_qa-archives/shilie-qa-<stamp>.tar.gz`）。
- [ ] 漂移检查：`.venv\Scripts\python.exe scripts/deploy_admin_console.py --check` —— 看清哪些文件会变，漂移项与本次改动一致。
- [ ] 干跑：`.venv\Scripts\python.exe scripts/deploy_admin_console.py --dry-run`。

## 2. 发布

```powershell
cd E:\project\agents\shilie-synced-20261109
$env:ADMIN_BASIC_USER='shilie'; $env:ADMIN_BASIC_PASS='<口令>'
.\.venv\Scripts\python.exe scripts\deploy_admin_console.py
```

脚本做的事：构建（`VITE_PUBLIC_PATH=/admin/` + `--base=/admin/`）→ 打包 → scp → 备份旧静态目录 →
解包到 `.new` 后原子换位 → 按哈希同步后端文件（先备份）→ 应用迁移（`shilie_pvapp`→`shilie_app`）→
重启 `shilie-preview` → 等 health → 冒烟。

**冒烟断言（全部必须过）**：

| 检查 | 期望 |
|---|---|
| `http://127.0.0.1:18771/health` | 200 |
| `/admin/index.html` 无凭据 | 401 |
| 旧路径 `/static/vue/admin/index.html` | 404 |
| `/admin/index.html` 带 basic auth | 200 |
| `/admin` 带 basic auth | 301 |

> 坑：basic auth 先于目录重定向，`/admin` **不带凭据是 401 不是 301**——冒烟必须带凭据断言 301。

## 3. 发布后（验收）

- [ ] 契约测试（打真实服务）：
  ```powershell
  $env:QA_BASE_URL='https://1.12.68.155:8771'; $env:QA_ORIGIN=$env:QA_BASE_URL
  $env:QA_USERNAME='luojiee'; $env:QA_PASSWORD='<应用密码>'
  .\.venv\Scripts\python.exe -m pytest tests/test_admin_console.py -q     # 期望 16 passed
  ```
- [ ] 浏览器验收（可选，系统 Edge）：
  `node E:\project\agents\output\web\admin-formalize-20261208\verify-admin.mjs <应用密码> shilie <basic口令>`（期望 17/17）
- [ ] 再跑一次 `--check`：**漂移 0**（证明本地=线上）。
- [ ] 在 `DESIGN.md` 顶部追加本轮记录（决策 + 证据 + 备份戳）。

## 4. 回滚

```powershell
.\.venv\Scripts\python.exe scripts\deploy_admin_console.py --rollback <stamp>
```

还原 `/opt/shilie/static-admin` 与后端文件（`py-<stamp>`），重启并等 health=200。
**数据库函数不回滚**：`community_admin_console.sql` 是 `CREATE OR REPLACE` 幂等脚本，回滚代码后函数仍可留着
（只读、只有在职 moderator 能调）；真要删：

```sql
DROP FUNCTION IF EXISTS community.admin_overview(bytea);
DROP FUNCTION IF EXISTS community.admin_moderation_queue(bytea,integer);
DROP FUNCTION IF EXISTS community.admin_sessions(bytea,boolean,integer);
```

## 5. 已知边界

- 发布脚本写的是 release 的 `site-packages`（历史遗留的落点）；真正的长期方案是用仓库的 `deploy_release.py` 重建 release，
  本脚本是在那之前的止血。
- `shilie/admin` 是从 `output/pure-admin` 拷入的源码；`output/pure-admin` 里的 `*.mjs` 验收脚本仍在工作区。
  后续只改 `shilie/admin`，别再改 `output/pure-admin/src`。
- 静态目录不在 systemd 的 `ReadWritePaths` 内，换产物需要 root 解包（脚本已通过 ssh root 执行）。
