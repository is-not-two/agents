# 参与贡献

感谢你愿意帮时列变得更好。这是一个仍在快速收敛的个人工作台，**小步、可验证、可回滚**的改动最受欢迎。

## 开始之前

- 日常开发分支是 `develop`，请从它拉分支并把 PR 合回 `develop`；`master` 只保留稳定版本。
- 先搜索已有 Issue；较大的功能或架构调整请先开 Issue 对齐目标，再写代码。
- 适合第一次参与的方向：文档修正、错误提示与空态改进、为 `tests/` 补充纯逻辑回归、修复已有 Issue。
- 不要提交：`.env`、任何密钥/令牌、真实服务器地址、个人账号、邀请码、生产数据库导出、`output/` 中的验收产物。

## 本地检查

```bash
# 前端（演示 / 构建）
cd shilie && npm ci && npm run build && cd ..

# 后端格式与测试
python -m ruff check src scripts tests
python -m pytest -q tests/test_cocreate.py tests/test_auth_module.py tests/test_frontend_contract.py

# 只读门禁（与 CI 对齐）
python scripts/ci_gate.py
```

CI 在 `ubuntu-24.04` 上运行 `scripts/ci_gate.py`，不依赖数据库与 Docker。需要 PostgreSQL 的测试请保持可跳过或在独立数据库上运行，不要连生产环境。

## 提交规范

- 提交信息：`type(scope): 内容`，type 取 `feat` / `fix` / `docs` / `test` / `perf` / `refactor` / `chore` / `ci`。
- 一个 PR 只做一件事；代码与文档尽量分开提交，便于审读与回滚。
- 新增/修改行为时同步更新测试与相关文档（例如 `docs/`）。
- API 变化需同步 `docs/openapi.json`（运行 `python scripts/openapi_contract.py --update` 后再检查差异）。
- 前端接口调用变化请确保 `scripts/frontend_api_contract.py` 通过。

## 代码风格

- Python 3.10+，公共函数写类型注解与简短 docstring；业务错误用现有异常体系，避免裸 `except`。
- 配置从 `config/` 与环境变量读取，不要在代码里硬编码密钥、服务器地址或魔法数字。
- Vue 源码在 `shilie/src/`；`src/rag_tech_retriever/api/static/vue/` 是构建产物，不要手改。
- 数据迁移/权限变化默认不自动执行；新增 SQL 请写清管理员执行方式与回滚边界。

## 安全与隐私

- 发现安全问题请**不要公开开 Issue**，按 [SECURITY.md](SECURITY.md) 私下报告。
- 测试或文档中需要地址时用 `example.com`、`203.0.113.0/24` 等保留示例；不要粘贴真实用户内容。
- 本项目采用 [Contributor Covenant 2.1](CODE_OF_CONDUCT.md)；请友善、就事论事。

## 许可

提交 PR 即表示你的贡献按本仓库 [MIT License](LICENSE) 授权，且你确认有权提交这些代码。
