# PSCAD Light 使用指南

PSCAD Light 是面向 PSCAD 仿真实验的轻量级只读复查 MCP 与科研记录工具，配合官方 PSCAD SDK 使用。离线复查笔记、证据与波形无需启动 PSCAD 或占用许可。

| 场景 | 入口 |
| --- | --- |
| 具备 SDK 执行权，在独占副本上编辑、保存、重开与求解并留存记录 | Python `Capture` 记录，完成后本地 `publish`（只读 MCP 不执行脚本） |
| 已有可信笔记修订，只读复查参数、编译证据与波形 | `pscad-light read` 或 stdio MCP（`serve-project` / `serve`） |
| 发现工程旁已有案例或冻结研究脚本 | `pscad-light list` / `freeze` / `verify` |
| 按需短生命周期交互探索（复用副本连接） | `pscad-light repl start/exec/status/stop` |

## 安装与卸载

`pscad-light 0.1.2` 已将 `mcp` 设为默认依赖，并随包携带 `pscad-sdk-edit` Skill（`SKILL.md` 及 4 份 `references/*.md`）。若遇本机代理超时，可先清空 `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY` 等代理环境变量。

推荐使用 `setup` 一条命令同时完成 MCP 注册/卸载与 Skill 投放（可选 `--project <dir>`、`--force`、`--remove`、`--dry-run`）：

```powershell
uvx --from "git+https://github.com/Hedong3/PSCAD-Light.git" pscad-light setup --agent claude|codex|gemini [--remove]
```

分步手动挂载与卸载命令见 [README.md](../README.md#安装方法)。

```powershell
uv tool install "git+https://github.com/Hedong3/PSCAD-Light.git"
pscad-light install-skill --target <目录>
```

`install-skill` 将完整 Skill 复制到 `<目录>/pscad-sdk-edit/`；目标已存在时需显式附加 `--force` 覆盖。

## Codex Plugin 安装、升级与卸载

仓库内 [portable Plugin](../packaging/plugin/README.md) 将 MCP、Skill、版本清单与运行时入口作为一个整体交付。操作前先运行镜像校验，并将范围限定到显式指定的 `CODEX_HOME`：

```powershell
python -B tools/plugin_delivery.py --check
$codexHome = Read-Host '目标 CODEX_HOME 的绝对路径'
pwsh -NoProfile -File ./tools/pscad-light-plugin.ps1 -Action install -CodexHome $codexHome
pwsh -NoProfile -File ./tools/pscad-light-plugin.ps1 -Action status -CodexHome $codexHome
```

- 将 `-Action` 改为 `upgrade` 可更新同一 marketplace 下的当前版本；改为 `uninstall` 仅移除 `pscad-light` marketplace 与插件缓存，不删除用户 Skill 或实验目录。
- 插件进程按当前会话工作目录定位唯一 PSCAD 工程，只读该工程旁 `.pscad-light/` 中的实验记录。`notebook` 列出可复查实验摘要，后续工具用 `job_id` 定位记录。
- 首次安装后启动新会话，核对已登记、已安装、已启用、Skill 可发现和 MCP 已连接五个状态。在 Windows 沙箱环境中若子进程被客户端拦截，属客户端运行环境限制。

## 实验记录与侧目录

默认以单个 PSCAD 工程/Case 文件为输入，在其父目录创建同盘邻接的 `.pscad-light/`，包含 `scripts/`、`experiments/`、`runs/`、`manifests/`、`reports/`。原始 `.pscx`、`.pswx`、`.pslx` 只读，SDK 仅操作 `runs/` 中的独占副本。

- `Capture.for_project(project_path, request, project, origin)` 默认按上述布局创建记录，`prepare(..., output_parent=None)` 默认写入 `.pscad-light/runs/`。
- `Capture(base, ...)`、`lookup(base, ...)`、`publish(archive, ...)` 和 `serve <archive> <pin>` 也支持显式指定目录路径。
- 多工程目录必须明确指定 `.pscx`/`.pswx`/`.pslx` 文件；符号链接、reparse path 与嵌入原工程目录的副本路径会被拒绝。

每个请求只对应一次求解。派发前先调用 `lookup(base, request)`；已受理或状态未知时保留原目录继续核查，绝不补发。

```python
from pathlib import Path
from pscad_light.record import BuildLog, Capture, lookup

base = Path(".pscad-light/experiments")
request = "case-001"
project_name = "Demo"
origin = "single-case-script"
run_dir = Path(".pscad-light/runs/case-001")
inputs = {"case.pscx": run_dir / "Demo.pscx"}
dependencies = {}

if lookup(base, request)["status"] != "absent":
    raise RuntimeError(f"request already recorded: {request}")

task = Capture(base, request, project_name, origin)
before = {"Main/1": {"G": "0.5"}}
task.snapshot("before", inputs, before)

# 按授权通过官方 SDK 编辑，在同一实例读回实际参数和邻件
actual = {"Main/1": {"G": "1.0"}}
task.snapshot("memory", inputs, actual)

# 确认完整待存范围并调用 SDK 保存后
saved = actual
task.snapshot("saved", inputs, saved)

# 退出后用新实例重开（X4 可传入 wire = BuildLog() 作为 rxtx_logger）
reopened = saved
wire = BuildLog()
task.snapshot("reopened", inputs, reopened)
task.job["sessions"] = []
settings = {"sample_step": "250", "time_duration": "0.00025", "output_filename": "Data.out"}
task.prepare(inputs, settings, reopened, run_dir, dependencies)

wire.task = task
try:
    result = None  # 替换为官方 SDK 调用，例如 case.run()
    logs = ""      # 替换为日志文本，例如 "\n".join(map(str, case.messages()))
except BaseException as error:
    task.finish(error=type(error).__name__)
    raise
finally:
    wire.task = None
task.finish(response=result, logs=logs)
```

> 注：内置 `.inf/.out` 波形解析当前面向 X4 10 通道分片格式（`*_01.out`、`*_02.out` 等）。

实验记录终结后，通过 `pscad_light.store.publish(task.root, fields, previous=None)` 或 CLI 持久化笔记（`fields` 为含 `question`/`change`/`observations`/`interpretation`/`unknowns` 的 UTF-8 JSON）：

```powershell
$pin = Get-Content -Raw -Encoding utf8 $fieldsFile | pscad-light publish $archive
# 后续更新时附加 --previous $pin
```

## 案例发现与脚本冻结

### 继续上次的研究

先读课题已有首页的**工程笔记**，确认基准模型、选用理由和约束。没有首页时，可直接打开主题 README，例如 `.pscad-light/cases/recovery/README.md`。同目录下的模型共享侧目录，即使指定了工程文件，也要核对记录对应的模型路径和版本。文档可沿用原位置和写法。

用一份**研究笔记**比较同一问题下的多次实验。例如研究故障恢复时间时，两次故障的清除时刻不同，直接按仿真绝对时间叠图会混淆恢复用时。先核对测点和单位，以各自清除时刻为时间零点，统一观察窗口和恢复判据。收尾只更新变化，写清失败条件、方案取舍、未决项和下一步。

从主题笔记用相对链接指向每份**实验记录**（如 `../../experiments/experiment-A/note.json`），记下 `job_id` 和笔记修订摘要。单次实验仍用原有五字段。按下文的 `notebook` 核对已发布记录，再查重开读回、编译件或波形。若证据与笔记冲突、修订不符或链接缺件，列明差异并将相关结论保留为未决。

离线图表另关联输入修订、通道、分析参数与冻结脚本清单（如 `../../freeze/experiments/plot-A/manifest.json`）。复算前核对实际执行版本，不能用后来改动的工作版或整理版代替。后续改进见[长期路线图](ARCHITECTURE.md#长期路线图)。

### 只读案例发现

`pscad-light list <project-or-case>`（或 `pscad_light.discovery.list_cases(project_path)`）只读枚举工程旁 `.pscad-light/` 中的案例目录、`experiments/experiment-*/` 与带上下文文件的直接子目录，不扫描工程外目录、不执行脚本、不加载 SDK、不返回波形。输出 JSON 分别报告 `working`、`frozen`、`evidence` 状态；缺失内容标为 `unknown`/`incomplete`，损坏或越界项列入 `issues`。

按 `list` 返回的 `sources` 阅读案例原文。工程首页 `.pscad-light/README.md` 请直接打开，`list` 跳过它，普通 Markdown 不进入 `notebook`。运行清单摘要取自显式清单、笔记、旧版快照顶层或派发事实。缺失或冲突时显示 `unknown`，冲突见该案例的 `issues`。可用 `experiment` 的 `stages.dispatch.facts.run_manifest_sha256` 核对派发时的记录，摘要相符只说明文件关联。

### 冻结与验真

`freeze` 将显式声明的入口、模块和配置复制为只读副本，写入 `.pscad-light/freeze/experiments/<id>/files/` 并生成 `manifest.json`（`schema_version=1`），源码不进入 `.blob`：

```powershell
python -B -m pscad_light freeze $project $work --entrypoint run_case.py `
  --module helper.py --config settings.json --source-revision model-r3 `
  --job-id job-123 --request-id request-123 --freeze-id case-123
python -B -m pscad_light verify .pscad-light/freeze/experiments/case-123 `
  --facts '{"job_id":"job-123","source_revision":"model-r3"}'
```

`verify` 只读核对文件摘要和关联键；返回的 `matched` 仅表示未串档，不表示脚本执行成功或结论成立。

## 只读复查

独立复查时仅交付 `note.json` 及可达的 SHA-256 命名 `.blob`，脚本与私有清单不随包分享。从可信渠道获取笔记修订摘要 `$pin`，用以下命令启动单笔记复查。

```powershell
pscad-light serve $archive $pin
```

四项只读工具均声明 `readOnlyHint=true` 与 `openWorldHint=false`，CLI `read` 与 MCP 共用同一实现：

| 工具 | 参数与读法 |
| --- | --- |
| `notebook` | 无参数。工程级 `serve-project` 在 `cases[]` 列出可复查实验及当前修订。单笔记 `serve` 或 `read` 用传入的摘要校验当前笔记。区分 `fields` 中的主张与 `ref` 中的版本、作业和快照。 |
| `experiment` | 传 `job_id`。查看 `record.input`、`solver`、`stages`、`missing_or_changed`、`native` 与 `input_status`。 |
| `evidence` | 传 `job_id` 与 `section`。`events`、`logs` 可直接读；`compiled`/`index` 传原名作 `name`；`model` 传 `stage` 与 `name`，可选 `compare_to` 输出逐行差异。每页最多 200 行。 |
| `waveform` | 传 `job_id` 与整数数组 `pgb`，返回时间与所选原生文本列。`offset` 从 0 计，每页最多 1000 行。 |

```powershell
$note = pscad-light read $archive $pin notebook | ConvertFrom-Json
$query = @{job_id=$note.ref.job_id} | ConvertTo-Json -Compress
pscad-light read $archive $pin experiment $query
```

`read` 成功输出 JSON，参数错误、修订不符或证据不可读时向标准错误输出短提示并返回退出码 2。波形归属要求 `.inf` 主名匹配预期、EMTDC 起止事件同属该 Case、终态成功且分片完整；`waveform_job=null` 时仅引用可读片段，不宣称属于完整作业。

## 按需交互探索（REPL）

在需要连续试探模型或 SDK 属性时，可复用目标 Python 的 `ipykernel`（默认空闲 30 分钟自动退出，退出不强杀 PSCAD 窗口）：

```powershell
pscad-light repl start --project $project --python $pythonExe
pscad-light repl exec --project $project --code "1 + 1"
pscad-light repl status --project $project [--python $pythonExe]
pscad-light repl stop --project $project
```

状态仅写入 `<project.parent>/.pscad-light/runs/_repl/`；探索定型后切回独立脚本并用 `freeze` 归档。

## 验证与重放

常规开发在仓库根目录运行定向测试与镜像校验（详见 [AGENTS.md](../AGENTS.md#3-精简验证分层)）：

```powershell
python -B -m pytest -q tests/test_cli.py tests/test_review.py
python -B tools/plugin_delivery.py --check
```

评审归档时可使用只读重放脚本核对交接目录（勿传含模型子目录的工作目录）：

```powershell
python -I -B tests/replay.py $archive $pin --audit
```
