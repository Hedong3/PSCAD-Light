> **接力状态**：主理=GPT | 当前=工程笔记改进方案评审 | 状态=待验收

# PSCAD Light 工程笔记与跨会话接力改进计划

当用户说“继续上次的故障恢复研究”时，新会话应能从工程目录找到基准模型、已试方案、相关实验和可复用脚本，说明哪些判断仍需验证，并提出下一步。首次接手无需启动 PSCAD，也无需翻阅旧对话。

**本次只提交方案。** 建议先用现有 Markdown、Skill 和只读查询走通一次交接，再根据实际缺口改代码。首轮范围和测试清单待确认。

## 三类记录各写什么

| 记录 | 建议入口 | 内容与更新时机 |
| --- | --- | --- |
| 工程笔记 | 课题已有首页或 `.pscad-light/README.md` | 研究目标、当前基准及选用理由、关键模块、约束和研究主题链接。基准或架构变化时更新。 |
| 研究笔记 | `.pscad-light/cases/<主题>/README.md`，较长时再分出 `notes.md` | 围绕一个问题串起多次实验。保留比较口径、尝试及取舍、失败条件、证据链接和下一步。形成新判断时更新。 |
| 实验记录 | `.pscad-light/experiments/experiment-<请求号>/note.json` | 一次实验保留现有五项内容，即问题、改动、观察、解释和未知项。通过 `job_id` 和笔记修订摘要定位证据。 |

已有文档可直接链接，无需搬迁或补齐模板。只做拓扑探索、编辑或离线分析时，按需记下有复用价值的发现，无需为写笔记创建求解作业。工程特有的坑记在对应主题，跨工程复现后再考虑写入通用 Skill。

## 一份能接手的研究笔记

以下示例假设笔记位于 `.pscad-light/cases/recovery/README.md`。模型和实验均为虚构，作业号和修订摘要用代号表示。前三行使用现有 `list` 能识别的字段，其余正文自由编写。

```markdown
- 研究问题：故障持续时间改变后，有功功率恢复时间是否变化？
- 适用工程/模型版本：M1
- 脚本入口：../../scripts/recovery.py

两次实验都保留 MMC 内环。其余输入是否一致仍需核对。

| 工况 | 实验记录 | 作业号 | 笔记修订 |
| --- | --- | --- | --- |
| 故障 0.1 s | [A](../../experiments/experiment-A/note.json) | job_A | pin_A |
| 故障 0.2 s | [B](../../experiments/experiment-B/note.json) | job_B | pin_B |

两次故障的清除时刻不同，按仿真绝对时间叠图无法直接比较恢复用时。
绘图工作版已改动。复算原图时，先用运行清单核对[冻结脚本](../../freeze/experiments/plot-A/files/recovery.py)。

下一步先核对两次输入和测点，再以各自故障清除时刻为零点，
按同一容差和持续时间复算。证据不足时保留未决结论。
```

## 首轮建议 · 用一份研究笔记关联多次实验

1. **接手时先定位。** 直接读工程首页，用 `pscad-light list <project-or-case>` 发现案例及来源文件。当前 `list` 不收录侧目录根部的首页，普通 Markdown 也不会自动出现在 MCP 的 `notebook` 中。
2. **按问题查证。** 研究笔记用相对链接指向每次实验和相关脚本。用 `notebook` 找到已发布记录，再按 `job_id` 查询 `experiment`、`evidence` 或 `waveform`。独立复查时从可信来源核对修订摘要。笔记中的判断与读回事实冲突时，标出差异及待查项。
3. **结束时只更新变化。** 写明继续或放弃方案的原因、已验证范围和下一步。区分脚本工作版、实际执行版与整理版。模型或脚本发生实质变化后，旧结论保留原适用范围。

### 公开接口与边界

- 保持 `list_cases(project_path) -> dict[str, object]`、`ProjectReview.notebook(self) -> dict[str, object]`、`publish(root, fields, previous=None)` 及现有 CLI 用法不变。保留四个只读 MCP 工具和五个笔记字段。
- **Non-Goals**　不强制目录、表单或逐步记账，不引入数据库、常驻服务、自动电路判断或新 MCP 工具。未来 Python 拓扑与空间查询可为笔记提供模型事实，首轮不开发这些能力。

### 改动预算与验收

- 首轮拟改 [研究脚本参考](../src/pscad_light/skills/pscad-sdk-edit/references/research-scripts.md)、[使用指南](GUIDE.md) 和对应的 [Plugin 镜像](../packaging/plugin/skills/pscad-sdk-edit/references/research-scripts.md)。共 3 个文件，软预警为净增 60 行（含镜像），预计超线先说明原因。
- **人工验收**　用仓内合成夹具模拟同一主题下的两次实验。新会话仅凭工程入口应找到基准、两份记录及脚本版本，解释一项方案取舍，指出一个未核实条件并给出下一步。缺失记录能被明确指出，不把未核实结论当成事实。
- **拟复用测试，待批准**　仅运行 `test_list_cli_outputs_stable_json`、`test_list_complete_case_and_does_not_execute_script` 和 `test_project_review_lists_and_resolves_multiple_cases`。不新增测试。同步镜像后运行 `python -B tools/plugin_delivery.py --check`。通过后独立精简审查，按同一清单复验。

## 后续候选，未纳入首轮

| 优先顺序 | 现状与建议 | 验收依据 |
| --- | --- | --- |
| 先修复运行清单摘要 | [Capture](../src/pscad_light/record.py) 将摘要放在派发快照的 `facts.run_manifest_sha256`，但 [案例发现](../src/pscad_light/discovery.py) 只在快照顶层查找。合成记录已复现漏读。建议补读实际字段，保留现有显式清单来源。 | 同一实验的 `list` 与 `experiment` 返回一致的已记录摘要。缺失时仍标未知，摘要匹配仅用于核对关联。 |
| 再评估修订回溯 | [发布逻辑](../src/pscad_light/store.py) 保留 `previous` 摘要，替换正文后未自动保存旧稿。若需要复盘结论变化，可复用现有 `.blob` 保存被替换的正文。 | 能按摘要核对已留存的旧稿，当前笔记仍按当前修订校验。旧档缺少正文时明确说明无法恢复。 |
