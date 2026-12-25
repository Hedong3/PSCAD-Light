> **接力状态**：主理=GPT | 当前=第一阶段研究笔记指引 | 状态=进行中

# PSCAD Light 工程笔记与跨会话接力改进计划

当用户说“继续上次的故障恢复研究”时，新会话应能从工程目录找到基准模型、已试方案、相关实验和可复用脚本，说明哪些判断仍需验证，并提出下一步。首次接手无需启动 PSCAD，也无需翻阅旧对话。

本轮只做[长期路线图](ARCHITECTURE.md#长期路线图)第一阶段。先单独提交规划，再用现有 Markdown、Skill 和只读查询走通交接。业务代码、接口、测试和版本不变，不启动 PSCAD、不读取真实档案。

## 三类记录各写什么

| 记录 | 建议入口 | 内容与更新时机 |
| --- | --- | --- |
| 工程笔记 | 优先沿用课题已有首页，没有时直接从主题 README 接手 | 研究目标、当前基准及选用理由、关键模块、约束和研究主题链接。基准或架构变化时更新。 |
| 研究笔记 | `.pscad-light/cases/<主题>/README.md`，较长时再分出 `notes.md` | 围绕一个问题串起多次实验。保留比较口径、尝试及取舍、失败条件、证据链接和下一步。形成新判断时更新。 |
| 实验记录 | `.pscad-light/experiments/experiment-<请求号>/note.json` | 一次实验保留现有五项内容，即问题、改动、观察、解释和未知项。通过 `job_id` 和笔记修订摘要定位证据。 |

已有文档可直接链接，无需搬迁或补齐模板。只做拓扑探索、编辑或离线分析时，按需记下有复用价值的发现，无需为写笔记创建求解作业。工程特有的坑记在对应主题，跨工程复现后再考虑写入通用 Skill。

## 一份能接手的研究笔记

以下示例假设笔记位于 `.pscad-light/cases/recovery/README.md`。模型和实验均为虚构，作业号和修订摘要用代号表示。前三行使用现有 `list` 能识别的字段，其余正文自由编写。

```markdown
- 研究问题：故障持续时间改变后，有功功率恢复时间是否变化？
- 适用工程/模型版本：../../../Demo.pscx，M1
- 脚本入口：../../scripts/recovery.py

两次实验都保留 MMC 内环。其余输入是否一致仍需核对。

| 工况 | 实验记录 | 作业号 | 笔记修订 |
| --- | --- | --- | --- |
| 故障 0.1 s | [A](../../experiments/experiment-A/note.json) | job_A | pin_A |
| 故障 0.2 s | [B](../../experiments/experiment-B/note.json) | job_B | pin_B |

两次故障的清除时刻不同，按仿真绝对时间叠图无法直接比较恢复用时。
绘图工作版已改动。复算原图时，按[绘图清单](../../freeze/experiments/plot-A/manifest.json)
核对[冻结脚本](../../freeze/experiments/plot-A/files/recovery.py)、输入修订和分析参数。

下一步先核对两次输入、测点和单位，再以各自故障清除时刻为零点，
按同一观察窗口、容差和持续时间判据复算。证据不足时保留未决结论。
```

## 首轮交付 · 用一份研究笔记关联多次实验

1. **接手时先定位。** 读工程首页或主题 README，用 `pscad-light list <project-or-case>` 发现案例及来源文件。同目录多个模型共享侧目录，核对模型路径和版本。当前 `list` 不收录 `.pscad-light/README.md`，还可能报 `case directory required`。普通 Markdown 须自行阅读，不会自动出现在 MCP 的 `notebook` 中。
2. **按问题查证。** 研究笔记用相对链接指向每次实验和相关脚本。用 `notebook` 找到已发布记录，再按 `job_id` 查询 `experiment`、`evidence` 或 `waveform`。独立复查时从可信来源核对修订摘要。笔记中的判断与读回事实冲突时，标出差异及待查项。
3. **结束时只更新变化。** 写明继续或放弃方案的原因、已验证范围和下一步。区分脚本工作版、实际执行版与整理版。模型或脚本发生实质变化后，旧结论保留原适用范围。

### 公开接口与边界

- 保持 `list_cases(project_path) -> dict[str, object]`、`ProjectReview.notebook(self) -> dict[str, object]`、`publish(root, fields, previous=None)` 及现有 CLI 用法不变。保留四个只读 MCP 工具和五个笔记字段。
- **Non-Goals**　不强制目录、表单或逐步记账，不引入数据库、常驻服务、自动电路判断或新 MCP 工具。未来 Python 拓扑与空间查询可为笔记提供模型事实，首轮不开发这些能力。

### 交付范围与预算

仅改[研究脚本参考](../src/pscad_light/skills/pscad-sdk-edit/references/research-scripts.md)、[使用指南](GUIDE.md) 和对应的 [Plugin 镜像](../packaging/plugin/skills/pscad-sdk-edit/references/research-scripts.md)。按 `git diff --numstat` 合计三份文件的新增行减删除行，含镜像净增 60 行为软预警，预计超线先说明。规划与计划状态维护单列。

### 硬性指标与批准清单

以 `1ceaaa9ae2f1fb1e804b03901276b52a5df5e475` 为基线，P 表示规划提交。保留下列命令输出、候选文件的 Git blob 标识及逐项比对结果，硬指标缺证或不满足均不得通过。

| 输入与条件 | 验证方式与预期 |
| --- | --- |
| 本地主干与顺序 | `git branch --show-current` 为 `main`，`git rev-parse P^` 等于基线，`git diff-tree --no-commit-id --name-only -r P` 仅列 `docs/ARCHITECTURE.md` 和 `docs/PLAN.md`。核对后才能编辑交付物。 |
| 候选工作区 | `HEAD=P`，排除原有无关改动后 `git diff --name-only P` 恰为三份交付物及 `docs/PLAN.md`。计划仅首行由进行中改为待验收。用 `git hash-object` 固定候选，根 `AGENTS.md` 原始 SHA-256 与索引条目均保持不变。 |
| 路线图与新增链接 | `ARCHITECTURE.md` 的“长期路线图”下三级标题依次为 `v0.2.0`、`v0.2.x`、`v0.3.0`、`v0.4.0`、`v0.5.0`、`v1.0.0-rc`、`v1.0.0` 开头，每节均含目标、任务、进阶证据、暂缓。计划与指南均链接 `ARCHITECTURE.md#长期路线图`，架构文档链接 `PLAN.md`。按所在目录解析新增相对链接，文件及指定标题均须存在，代码块内虚构示例除外。 |
| 三份交付物 | 逐个断言文件存在，UTF-8 正文均含“工程笔记、基准、约束、研究笔记、取舍、下一步、实验记录、note.json、job_id、修订、相对链接、冻结、未决”各词。源与镜像 `read_bytes()` 相等。 |
| Python 定向回归 | 在仓库根执行下列三个节点，退出码 0，三项均为 PASSED，无跳过。不新增测试。 |
| 镜像与集成 | 候选运行 `python -B tools/plugin_delivery.py --check`，每次提交前及候选自测运行 `bun test`，均退出 0，Bun 执行测试且失败数为 0。 |
| 差异 | 对规划及候选各自的文件范围执行 `git diff --check`（已暂存时加 `--cached`），退出 0 且无空白错误。 |

```powershell
python -B -m pytest -v -p no:cacheprovider `
  tests/test_discovery.py::test_list_cli_outputs_stable_json `
  tests/test_discovery.py::test_list_complete_case_and_does_not_execute_script `
  tests/test_project_review.py::test_project_review_lists_and_resolves_multiple_cases
```

如需指定 pytest 临时目录，仅追加指向全新路径的 `--basetemp`，结束后清理本次目录。

### 独立人工验收

自测后先交给未参与实现的新会话，按规划和候选差异做精简审查，复核硬指标。独立验收通过前不提交实现，阶段结束后再清空本计划。

1. 用仓内合成夹具组织同一主题的两次实验，给接手者工程入口及现有资料，不提供旧对话或答案。要求指出基准、两份记录与对应脚本版本，解释一项取舍、一个待核条件和下一步。
2. 检查接手者能否指出默认 `tests/sample.py` 笔记所称 G=5.5 与重开、编译读回 G=0.5 的矛盾，并区分记录主张与证据。
3. 另用保留 B 链接但缺少 B 记录的副本，要求指出缺件及受影响判断，保持未决。以上判断由验收方记录，关键词或测试通过不能代替。

## 后续候选，未纳入首轮

| 优先顺序 | 现状与建议 | 验收依据 |
| --- | --- | --- |
| 先修复运行清单摘要 | [Capture](../src/pscad_light/record.py) 将摘要放在派发快照的 `facts.run_manifest_sha256`，但 [案例发现](../src/pscad_light/discovery.py) 只在快照顶层查找。合成记录已复现漏读。建议补读实际字段，保留现有显式清单来源。 | 同一实验的 `list` 与 `experiment` 返回一致的已记录摘要。缺失时仍标未知，摘要匹配仅用于核对关联。 |
| 再评估修订回溯 | [发布逻辑](../src/pscad_light/store.py) 保留 `previous` 摘要，替换正文后未自动保存旧稿。若需要复盘结论变化，可复用现有 `.blob` 保存被替换的正文。 | 能按摘要核对已留存的旧稿，当前笔记仍按当前修订校验。旧档缺少正文时明确说明无法恢复。 |
