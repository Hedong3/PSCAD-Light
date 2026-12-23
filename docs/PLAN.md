> **接力状态**：主理=哈基米 | 当前=v0.1.1 切片 1 实现 | 状态=进行中

# v0.1.1 切片 1：开源可用性与兼容

## 目标
- 将 `pyproject.toml` 的 `requires-python` 降至 `">=3.11"`，并移除空的 `[project.optional-dependencies]`（`mcp = []`），确保未发现 3.12+ 独占标准库 API。
- 删除残留 `bunfig.toml`。
- 修复 Plugin 交付缺口：`tools/plugin_delivery.py` 一并镜像并校验 `src/pscad_light/skills/pscad-sdk-edit/references/*.md`；同步清理 `tools/pscad-light-plugin.ps1` 与 `packaging/plugin/README.md` 中的 `[mcp]` extra 过时描述；补齐 `tests/test_plugin_delivery.py` 对 4 份参考文档一致性的断言。
- 新增零 PSCAD 合成体验脚本 `examples/quickstart.py`，修复 `docs/GUIDE.md` 中的 `Capture` 示例代码，并在 `README.md` 补充能力与权限边界表、`serve` 与 `serve-project` 差异及 3 步快速体验说明。
- 新增极简双平台 GitHub Actions CI（`.github/workflows/ci.yml`），覆盖 `windows-latest` 与 `ubuntu-latest` × Python `3.11` / `3.14`。

## Non-Goals
- 不修改 `repl.py`、`review.py`、`native.py`、`store.py` 业务代码。
- 不改变 4 个只读 MCP 工具的语义与接口。
- 不新增任何第三方依赖。
- 不向 Git 提交静态大归档文件。
- 不合并到 `main`，不推送远端。

## 改动文件
- `docs/PLAN.md`
- `pyproject.toml`
- `bunfig.toml`（删除）
- `tools/plugin_delivery.py`
- `tools/pscad-light-plugin.ps1`
- `packaging/plugin/README.md`
- `packaging/plugin/skills/pscad-sdk-edit/references/*.md`（同步生成）
- `tests/test_plugin_delivery.py`
- `examples/quickstart.py`（新增）
- `docs/GUIDE.md`
- `README.md`
- `.github/workflows/ci.yml`（新增）

## 验证清单
- [ ] `src/pscad_light/*.py` 与 `tests/*.py` 无 Python 3.12/3.13/3.14 独占标准库 API
- [ ] `python -B tools/plugin_delivery.py --sync` 后镜像均为 LF 行尾，且 `--check` 退出码为 0
- [ ] `python -B examples/quickstart.py` 退出码为 0 并输出摘要 JSON，无临时文件残留
- [ ] `python -B -m pytest -q` 全仓通过
- [ ] 文档相对链接有效，无禁词
