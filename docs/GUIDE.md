# PSCAD Light 使用指南

PSCAD Light 是面向 PSCAD 仿真实验的轻量级只读复查 MCP 与科研记录工具，配合官方 PSCAD SDK 使用。离线复查笔记、证据与波形无需启动 PSCAD 或占用许可。

| 场景 | 入口 |
| --- | --- |
| 具备 SDK 执行权，在独占副本上编辑、保存、重开与求解并留存记录 | Python `Capture` 记录，完成后本地 `publish`（只读 MCP 不执行脚本） |
| 按可信修订复查单份笔记、编译证据与波形 | `pscad-light read` / `serve` |
| 通过 MCP 复查工程旁的已发布笔记 | `pscad-light serve-project`（单工程）或 `serve-projects`（显式工程白名单） |
| 发现工程旁已有案例，或另行冻结、验真研究脚本 | `pscad-light list` / `freeze` / `verify` |
| 按需短生命周期交互探索（复用副本连接） | `pscad-light repl start/exec/status/stop` |

## 安装与卸载

`pscad-light 0.1.3` 默认依赖 `mcp`，随包提供 `pscad-sdk-edit` Skill（`SKILL.md` 及 4 份 `references/*.md`）。

推荐用 `setup` 一次注册 MCP 并投放 Skill。它注册默认从会话工作目录启动的单工程 `serve-project`。以下以 Codex 为例，其他客户端将 `--agent` 改为 `claude` 或 `gemini`。可用 `--project <dir>` 指定 Skill 投放目录，可选 `--force`、`--dry-run`，加 `--remove` 卸载。

```powershell
uvx --from "git+https://github.com/Hedong3/PSCAD-Light.git" pscad-light setup --agent codex
```

分步手动挂载与卸载命令见 [README.md](../README.md#安装方法)。

```powershell
uv tool install "git+https://github.com/Hedong3/PSCAD-Light.git"
pscad-light install-skill --target <目录>
```

`install-skill` 将完整 Skill 复制到 `<目录>/pscad-sdk-edit/`；目标已存在时需显式附加 `--force` 覆盖。

## Codex Plugin 安装、升级与卸载

上面的 `setup` 使用包内资源，无需插件目录。若通过 Codex 管理 [portable Plugin](../packaging/plugin/README.md)，请在源码仓库根目录运行安装器，指定目标客户端实际使用的 `CODEX_HOME`。需要 Codex CLI 和能导入 `mcp` 的 Python 3.11+。

```powershell
$codexHome = Read-Host '目标 CODEX_HOME 的绝对路径'
pwsh -NoProfile -File ./tools/pscad-light-plugin.ps1 -Action install -CodexHome $codexHome
```

安装和升级先从 `src/pscad_light` 生成并校验插件。Skill 由插件提供。安装器还会在指定的 `CODEX_HOME` 内注册一个同名普通 MCP 服务 `review`，指向已安装缓存的 `bin/serve.cmd`，不固定工程目录。该注册对使用此目录的会话生效。若已有普通 `review` 不属于本安装器或配置被改过，安装和升级会停止并保留原项。

插件也默认调用单工程 `serve-project`，要求会话工作目录仅含一个 PSCAD 工程文件。裸插件可能从插件缓存目录启动，生成文件或解压 ZIP 都不能保证工作目录正确。仅在 Codex CLI 0.177.4 验证过普通入口优先并继承线程工程目录。其他版本和桌面客户端需另行核对。新开工程会话，确认 Skill 可发现、MCP 已连接，核对 `notebook` 返回的工程及作业后再按 `job_id` 复查。

沿用同一命令和 `-CodexHome`，按需替换 `-Action`。

- `upgrade` 更新插件和注册入口。同版本重新生成不会刷新已安装缓存，需要替换同版内容时先卸载再安装。
- `status` 的 `reviewRegistration` 为 `ready` 仅表示注册匹配。`plugin-only` 表示仅有裸插件入口，`missing`、`stale` 和 `conflict` 分别表示缺失、失效和冲突。`skillSha256` 只反映本地插件目录，缺失时为 `null`。
- `uninstall` 移除本插件及其来源，仅删除安装器创建且仍匹配的普通注册。自定义项会保留，如其指向已移除的缓存，需自行核对路径。状态及卸载不生成镜像，也不要求 Python 或 MCP。

源码 ZIP 不含生成文件。手动注册前在仓库根目录运行 `python -B tools/plugin_delivery.py --sync`。生成器只更新清单内文件，遇到意外文件会停止，请先核对并移走。

离线交付可运行 `python -B tools/plugin_delivery.py --zip ../pscad-light-plugin.zip`，在仓库外创建新文件。解压时保留隐藏的 `.agents`，可将解压根目录注册为本地 marketplace。此方式仅提供裸插件，不会创建普通注册，运行依赖需另备。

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

`pscad-light list <project-or-directory>`（或 `pscad_light.discovery.list_cases(project_path)`）接受 PSCAD 工程文件或只含一个工程文件的目录。它只读枚举 `.pscad-light/` 中的 `cases/`、`experiments/experiment-*/`、`freeze/experiments/` 及带上下文文件的其他直接子目录。输出 JSON 分别报告 `working`、`frozen`、`evidence` 状态。缺失内容标为 `unknown` 或 `incomplete`，发现过程中的问题列入 `issues`。

按 `list` 返回的 `sources` 阅读案例原文。`list` 跳过侧目录根部的常规文件 `.pscad-light/README.md`，工程首页可直接打开。`list` 汇总显式清单、案例文档、笔记中的已记载运行清单摘要，也按 `job.json` 中的摘要文件名读取派发快照顶层或 `facts`，此处只做格式和冲突检查。摘要缺失或冲突时显示 `unknown`，冲突见该案例的 `issues`。`experiment` 通过已发布作业的引用读取并校验派发快照 blob 的内容摘要，可在 `stages.dispatch.facts.run_manifest_sha256` 核对当时记录的运行清单摘要。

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

独立复查时仅交付 `note.json` 及可达的 SHA-256 命名 `.blob`。从可信渠道获取笔记修订摘要 `$pin`。`serve` 在启动时校验该修订，`read` 在每次命令执行时校验该修订。修订不符或笔记、作业记录结构损坏时，固定修订读取报错。

```powershell
pscad-light serve $archive $pin
```

`pscad-light serve-project [project]` 在启动时发现一个工程旁的笔记。省略 `project` 时使用当前工作目录，加入新笔记或发布新修订后需重启服务。

在同一个 stdio MCP 会话中复查多个工程，可重复传入 `--project CODE PROJECT` 建立白名单。每个项目需有独立的 `.pscad-light/` 归档根，同一父目录下的工程不能同时映射。

```text
pscad-light serve-projects --project 01 "projects/first/first.pscx" --project 02 "projects/second/second.pscx" --project 05B "projects/third/third.pscx"
```

`serve-projects` 的四个工具每次都要求传入 `project`，可选代号见 `tools/list` 的输入 schema。先用 `notebook` 传 `{"project":"01"}` 查该工程的作业，再在其他调用中同时传入该工程代号及对应的 `job_id`。代号按字符串原样匹配，保留前导零。每次调用仅重新发现所选工程，下一次调用可看到新发布的笔记或修订。需要固定修订时，使用 `notebook` 返回的修订摘要另行运行 `serve` 或 `read`。

工程级案例发现和复查在枚举或读取前检查路径，跳过或拒绝符号链接、重解析点及存在多个硬链接的归档文件。对已发现的案例，`notebook.issues` 会报告被拒绝的 `note.json` 路径、损坏的发布笔记及无法装载其所指作业记录的问题。同名案例按发现顺序取首个可收录的记录，收录要求案例名和作业号均未被占用。快照和其他证据缺件可在对应作业的 `experiment` 中查询。

四项只读工具均声明 `readOnlyHint=true` 与 `openWorldHint=false`，CLI `read` 与 MCP 共用同一实现：

| 工具 | 参数与读法 |
| --- | --- |
| `notebook` | `serve-project` 和 `serve-projects` 在 `cases[]` 列出当前工程的可复查实验及修订。`serve` 或 `read` 用传入的摘要校验单笔记。只有 `serve-projects` 需要传 `project`。区分 `fields` 中的主张与 `ref` 中的版本、作业和快照。 |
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

可在仓库根目录运行定向测试，并只读校验已生成的插件。

```powershell
python -B -m pytest -q tests/test_cli.py tests/test_review.py
python -B tools/plugin_delivery.py --check
```

只读重放时请传入归档目录，勿传入含模型子目录的工作目录。

```powershell
python -I -B tests/replay.py $archive $pin --audit
```
