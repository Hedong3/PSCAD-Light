---
name: pscad-sdk-edit
description: PSCAD X4 官方 Automation SDK 副本编辑与自验，以及只读探索、拓扑查询、求解、离线分析和绘图脚本的留存与跨会话复用。可选参考。
---

# 用途

本 Skill 为单机、单信任用户的 PSCAD Light 工作提供唯一入口。它覆盖官方 Automation SDK 下的独占副本编辑与自验、只读探索和拓扑查询、经单独授权的编译/求解、以及离线分析和绘图脚本的留存与复用。对象编号、字段、路径和事件必须来自当次模型与当次事实，不从历史日志或窗口标题猜测。

# 共同安全边界

- 原始 `.pscx`、`.pswx`、`.pslx` 工程、工作区和库始终只读。所有修改和保存只走官方 PSCAD SDK，禁止编辑 XML。
- 以工程或 Case 为输入时，默认在其父目录使用同盘邻接的 `.pscad-light/`。SDK 独占副本、依赖清单、实验记录和报告分别放入约定的侧目录，输出位置必须独占且在求解前为空。
- 编辑、保存和运行分别需要明确授权。工具记录原始事实、结构和数据，Agent 自主选择分析方法并判断电路意义，不把工具变成规则驱动的电路分析器。
- 优先附着/复用已有 PSCAD 实例，脚本结束只卸载副本工程并释放连接，不关闭或强杀 PSCAD；不因复查接管其他会话，状态未知时保留现状、原记录和副本并报告缺证。

# 科研产物路径速查

默认根目录为实际工程或 Case 文件父目录下同盘邻接的 `.pscad-light/`，下表路径相对此根。工具支持且满足路径要求时，优先使用用户明确指定的位置。产物集中放在侧目录或合规的指定位置，避免散落在工程根目录。每次实验使用独占位置，求解前确认输出为空，目录与文件名可按课题需要选取并遵守工具约束。

| 路径 | 存放内容 |
| --- | --- |
| `scripts/` | 研究脚本的工作版与可复用入口。 |
| `experiments/` | Capture 请求、单次实验笔记（`note.json`）和 Capture 证据（blob）。 |
| `runs/` | SDK 独占副本、编译产物和原生输出（含波形）。 |
| `runs/_repl/` | 交互探索的 REPL 运行态。 |
| `manifests/` | 完整输入依赖清单。 |
| `reports/` | 分析结果、图表和分析报告。 |
| `README.md` | 工程首页。主题笔记可沿用现有位置，例如 `cases/<主题>/README.md`，用相对链接关联实验与证据。 |
| `freeze/experiments/<freeze_id>/` | 求解与离线分析共用的默认私有冻结位置，声明的文件存于 `files/`，清单为同级 `manifest.json`。显式指定 `private_root` 时改用 `<private_root>/<freeze_id>/`，指定根须在侧目录内或为外部归档根。 |

需要分享时，可将获准分享的资料导出到单独的位置。脚本、私有清单和秘密均不进入分享包，秘密也不写入 Capture facts。

# 任务类型路由

按需读取对应 reference，避免把条件性操作细节全部载入：

- 连接本机或用户指定远程设备、核对许可/桌面/版本/路径/进程、处理断连和收尾时，先读 [connection.md](references/connection.md)。
- 进行 SDK 编辑、保存、重开、编译、求解或实例核验时，读 [editing-and-run.md](references/editing-and-run.md)，并在涉及 Capture、原生输出或波形时再读 [evidence-and-waveforms.md](references/evidence-and-waveforms.md)。
- 进行交互式模型探索或连续试探参数时，使用按需短生命周期的 `pscad-light repl start/exec/status/stop`（开工先用 `repl status --python` 体检，运行状态仅限 `.pscad-light/runs/_repl/`）；连续实验期保留活跃 Kernel 复用 `pscad`，探索定型后整理为独立脚本并用 `freeze` 归档，借用 Kernel 时仅注入干净局部字典，详见 [connection.md](references/connection.md)。
- 查找或复用案例脚本、冻结/验证入口、确认 `.pscad-light/` 侧目录或发现已有案例时，读 [research-scripts.md](references/research-scripts.md)。
- 记录 Capture 阶段、编译输入、事件、native 查询、PGB/波形归属或判断失败边界时，读 [evidence-and-waveforms.md](references/evidence-and-waveforms.md)。
- 只读历史笔记、波形或 Capture 时无需连接 PSCAD、加载 SDK 或许可，但仍须遵守归档和证据归属边界。

# 当前不做

不新增独立 Skill、连接/编辑包装层、预建脚本库、守护进程或未经要求的外部客户端兼容接口（经授权的按需短生命周期 `repl` 除外）。不把案例登记变成模板或自动分析器，不推断保存/求解成功，不在无授权时编辑、编译、求解、发布或接管会话。
