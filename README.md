# PSCAD Light

> 非官方开源项目，与 Manitoba Hydro International (MHI) 及 PSCAD 官方无隶属或背书关系。使用前请确保本机具备合法 PSCAD 许可与官方 SDK。

面向 PSCAD 仿真实验的轻量级只读复查 MCP 与科研记录工具，配合官方 PSCAD SDK 使用，无需启动 PSCAD 或占用许可即可复查历史实验。

[详细指南](docs/GUIDE.md) · [架构概览](docs/ARCHITECTURE.md)

## 能力与权限边界

| 能力 | 权限范围 | 入口 |
| --- | --- | --- |
| 只读实验复查 MCP | 仅读归档或工程旁 `.pscad-light/`，不改工程、不执行脚本 | `serve` / `serve-project` / `serve-projects` / `read` |
| 记录与脚本冻结 | 仅写入 `.pscad-light/` 侧目录，不修改原始工程文件 | `Capture` / `publish` / `freeze` / `verify` |
| 按需交互探索 | 在目标 Python 子进程中执行用户传入代码（状态写入 `.pscad-light/runs/_repl/`） | `repl start/exec/status/stop` |
| 客户端配置投放 | 修改指定 Agent 的 MCP 注册与技能目录 | `setup` / `install-skill` |

`serve <archive> <pin>` 校验单个笔记的固定修订摘要（`<pin>`），适合跨会话或独立交付时的强固定复查；`serve-project` 按当前工作目录只读发现工程旁 `.pscad-light/` 中的全部可复查案例，适合工作区日常浏览。

需要在同一 stdio MCP 会话中复查多个工程时，使用 `serve-projects` [显式指定工程代号与路径](docs/GUIDE.md#只读复查)。

## 零 PSCAD 快速体验

需要 `Python >=3.11`。克隆仓库并安装依赖后，无需 PSCAD 或许可即可在 3 步内体验完整闭环：

```powershell
# 1. 生成并持久化合成归档示例（输出 archive、pin、read_command、serve_command 及摘要 JSON）
python -B examples/quickstart.py --out ./pscad-light-demo

# 2. 使用第 1 步输出的 archive 与 pin 只读读取笔记
python -B -m pscad_light read <archive> <pin> notebook

# 3. 使用第 1 步输出的 archive 与 pin 启动固定修订只读 MCP 服务（供支持 stdio MCP 的客户端接入）
python -B -m pscad_light serve <archive> <pin>
```

体验完毕删除 `./pscad-light-demo` 即可；不传 `--out` 时仍使用临时目录并自动清理。

## 核心功能

- **只读实验复查 MCP**：提供 `notebook`、`experiment`、`evidence`、`waveform` 4 个只读工具，按固定修订核对实验笔记、输入参数、编译与运行日志、模型逐行 Diff 以及原生 `.inf/.out` 波形数据。
- **工程旁案例发现**：通过 `list` / `serve-project` 只读发现工程目录旁 `.pscad-light/` 下的实验归档、笔记与冻结清单。
- **脚本冻结与验真**：通过 `freeze` / `verify` 冻结实验或分析脚本并生成 SHA-256 清单，事后核对归属、防止结果串档。
- **随包避坑 Skill**：通过 `install-skill` 一键导出内置 `pscad-sdk-edit` 技能与 4 份参考文档，辅助编写 PSCAD SDK 脚本。
- **按需交互探索**：通过 `repl start/exec/status/stop` 在 `.pscad-light/runs/_repl/` 复用短生命周期 `ipykernel`（零新增依赖，默认空闲 30 分钟自动退出，退出不强杀 PSCAD 窗口）。

## 安装方法

安装前需本机具备 `Python >=3.11`、`uv` 与 `git`。

### 一条命令同时安装 MCP 与 Skill（推荐）

```powershell
uvx --from "git+https://github.com/Hedong3/PSCAD-Light.git" pscad-light setup --agent claude
uvx --from "git+https://github.com/Hedong3/PSCAD-Light.git" pscad-light setup --agent codex
uvx --from "git+https://github.com/Hedong3/PSCAD-Light.git" pscad-light setup --agent gemini
```

支持 `--project <dir>` 安装到项目级目录、`--force` 覆盖已有 `pscad-sdk-edit`、`--dry-run` 仅预览计划命令。若本机未找到对应 CLI，仍会完成 Skill 投放并输出手动注册命令。

### 分步手动挂载（备选）

| Agent | 挂载命令 |
| --- | --- |
| Claude Code | `claude mcp add pscad-light -- uvx --from "git+https://github.com/Hedong3/PSCAD-Light.git" pscad-light serve-project` |
| Codex | `codex mcp add pscad-light -- uvx --from "git+https://github.com/Hedong3/PSCAD-Light.git" pscad-light serve-project` |
| Gemini CLI | `gemini mcp add pscad-light uvx --from "git+https://github.com/Hedong3/PSCAD-Light.git" pscad-light serve-project` |

### 全局安装与 Skill 投放

```powershell
uv tool install "git+https://github.com/Hedong3/PSCAD-Light.git"
pscad-light install-skill --target "<目标技能目录>"
```

目标目录已存在 `pscad-sdk-edit` 时可附加 `--force` 覆盖。

## 卸载方法

### 一条命令同时卸载 MCP 与 Skill（推荐）

```powershell
uvx --from "git+https://github.com/Hedong3/PSCAD-Light.git" pscad-light setup --agent claude --remove
uvx --from "git+https://github.com/Hedong3/PSCAD-Light.git" pscad-light setup --agent codex --remove
uvx --from "git+https://github.com/Hedong3/PSCAD-Light.git" pscad-light setup --agent gemini --remove
```

`--remove` 仅删除目标技能根目录下的 `pscad-sdk-edit` 子目录，不影响其他技能。

### 分步手动卸载（备选）

```powershell
uv tool uninstall pscad-light
uv cache clean pscad-light

# 按需移除对应 Agent 的 MCP 注册
claude mcp remove pscad-light
codex mcp remove pscad-light
gemini mcp remove pscad-light
```

如已手动投放 Skill，按需删除目标目录下的 `pscad-sdk-edit` 文件夹。

## 许可证

本项目基于 [MIT License](LICENSE) 开源。
