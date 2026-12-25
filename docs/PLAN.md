> **接力状态**：主理=GPT | 当前=第二阶段案例发现与离线复算 | 状态=进行中

# 第二阶段 · 校准案例发现，用既有研究检验接手效果

对应[长期路线图 v0.2.x](ARCHITECTURE.md#长期路线图)。本轮只修派发清单摘要漏读和侧目录根部 README 误报。开发和回归只用合成资料。合成检查通过后，由协调者另行组织真实档案的独立离线验收。

## 提交顺序与范围

在本地 `main` 从 `db23e77d2e74bf7e436ff0e160a904dae7fce919` 单独提交本计划，记为 P。用 `git rev-parse P^` 核对父提交，`git diff-tree --no-commit-id --name-only -r P` 必须只列 `docs/PLAN.md`。核对后停在规划提交，确认以下超出 3 文件的范围后才实施。

| 用途 | 预计路径 |
| --- | --- |
| 只修改发现逻辑和对应回归 | `src/pscad_light/discovery.py`、`tests/test_discovery.py` |
| 同步替换两个已过期的说明，保留复查边界 | `docs/GUIDE.md`、`src/pscad_light/skills/pscad-sdk-edit/references/research-scripts.md` |
| 发布包逐字节镜像，不另写逻辑 | `packaging/plugin/runtime/pscad_light/discovery.py`、`packaging/plugin/skills/pscad-sdk-edit/references/research-scripts.md` |

沿用仓规约 200 行的软预警，以 `git diff --numstat P` 对以上六文件合计新增和删除行，含两份镜像。预计超线先停下说明原因。计划状态维护单列，根 `AGENTS.md` 及其他既有改动的内容和暂存状态保持不变。

保持 `list_cases(project_path) -> dict[str, object]`、`ProjectReview.notebook(self) -> dict[str, object]`、`Review.experiment(self, job_id: str) -> dict[str, object]`、`publish(root, fields, previous=None)` 和 `Capture.prepare(self, inputs, settings, facts, output_parent=None, dependencies=None)` 不变。沿用 `pscad-light.case-list.v1`、现有 CLI 及只读 MCP 的 `notebook`、`experiment`、`evidence`、`waveform`。

**非目标**　发现与复查不新建索引、递归搜摘要或执行案例脚本。不改 Capture、发布与复查逻辑，不做旧稿存储或回溯、拓扑辅助库、新框架、安装、版本变更或发布。开发不读写真实档案，不连接 SDK、PSCAD 或远程设备。

## 合成回归的硬指标

### 派发清单摘要

在仓内临时合成工程用 `Capture.for_project`、`Capture.prepare`、`finish` 和 `pin = publish(root, fields)` 产生可复查实验。令 K 为 `run_manifest_sha256`，D 为合成清单原始字节的 SHA-256，派发时传入 `facts={K: D}`。从实验目录 `job.json` 的 `snapshots.dispatch` 定位同目录 `<摘要>.blob`，只补读 `dispatch.facts.run_manifest_sha256`，保留旧版快照顶层 `snapshot[K]`。

按 `context.job_id` 在 `list_cases(project)["cases"]` 中定位同一实验。断言作业号与 `Review(root, pin).experiment(job_id)["record"]["job_id"]` 相同，且 `case["context"][K] == report["stages"]["dispatch"]["facts"][K] == D`，其中 report 为上述复查结果。摘要只用于核对关联，不能证明脚本执行或参数生效。

| 同一案例的输入 | 必须得到的结果 |
| --- | --- |
| 仅有既有显式清单（`case.json`、`manifest.json` 或 `run_manifest.json`）、旧版快照顶层或新派发事实中的有效摘要 | 各自可读。保留笔记及带标签文本的既有取值入口。 |
| 多来源同一有效摘要 | 返回该摘要，无该字段冲突。 |
| 多来源有效摘要不同，含显式清单与派发事实、快照顶层与事实冲突 | `context[K]` 为 `unknown`，案例 `issues` 含 `conflicting run_manifest_sha256`，不得静默选值。 |
| 无摘要或仅有无效摘要 | 缺失为 `unknown`。无效字符串按现有 64 个十六进制字符的规则诊断，返回 `unknown` 并保留 `run_manifest_sha256: invalid digest`。 |

### 侧目录根部首页

用同一侧目录下的普通案例、`cases/<主题>/README.md` 和已发布实验建立对照。加入 `.pscad-light/README.md` 前后分别调用 `list_cases(project)` 和新建的 `ProjectReview(project).notebook()`。各自的 `cases` 与 `issues` 前后相等，原案例、主题来源和已发布作业都在，根首页不成为案例、不进入 MCP，也不产生 `README.md: case directory required`。

仅在枚举侧目录根部时豁免这个文件。另放 `cases/README.md` 时仍报告 `cases/README.md: case directory required`。对每组只读调用比较前后文件清单与字节摘要，脚本执行标记始终不存在。

## 批准的测试与证据

确认范围后先只在 `tests/test_discovery.py` 加以下两个测试。旧实现上运行这两个节点，分别应因摘要为 `unknown`、根首页产生目录误报而断言失败。保存失败断言，环境或夹具错误不算复现。再改实现并重跑，两个节点均须通过。

```powershell
python -B -m pytest -v -p no:cacheprovider `
  tests/test_discovery.py::test_list_capture_run_manifest_sha256 `
  tests/test_discovery.py::test_list_and_notebook_ignore_sidecar_root_readme
```

候选自测与独立验收使用同一清单。以下三个模块分别覆盖案例发现、多实验复查与冻结清单，基线各有 7、3、5 项。连同新增两项，要求 17 项全部执行并通过，无跳过、失败或错误。仅按需追加全新 `--basetemp` 并清理本次目录。不跑全量或安装测试。无关的 `tests/test_repl.py::test_repl_real_ipykernel_roundtrip_smoke` 受依赖条件限制，不在本清单内。

```powershell
python -B -m pytest -v -p no:cacheprovider tests/test_discovery.py tests/test_project_review.py tests/test_freeze.py
python -B tools/plugin_delivery.py --check
bun test
git diff --check P
```

命令在仓库根运行，P 用实际规划提交替换。均须退出 0。每次提交前运行 `bun test`，须实际执行且无失败。用 `git diff --name-only P` 排除原有无关改动后只含上列六文件及必要的计划状态维护。提交前 `git diff --cached --check` 无错误并核对精确暂存范围。两组源与镜像分别满足 `read_bytes()` 相等。

用 `rg -n '可能漏列|可能漏读|可能报 .*case directory required'` 查指南、Skill 参考和对应镜像，旧提示应无匹配。逐份核对新说明涵盖派发事实、冲突与未知、根首页需直接阅读且不作为案例，保留可信修订和脚本执行证据的限制。

## 独立验收与真实复算

开发方自测后用 `git hash-object` 标识候选，计划改为待验收。协调者另派未参与实现的新会话对照 P 和候选差异做精简审查，独立复核清单及旧版失败证据。合成通过后，协调者另派未参与实现的新会话，只读、完全离线接手既有 V09 研究。仅使用明确授权的档案范围，外部档案根须显式指定 `PSCAD_MCP_TEST_ARCHIVE_ROOT`，不改写、迁移或补造旧档。

1. 先核对两份可信修订，逐项确认模型版本、实际脚本及输入依据、作业号和波形归属、测点、单位与分析参数。旧档布局能否由 `list` 直接发现单独记录，不可发现时按可信修订只读复查，不把复算成功写成发现成功。
2. 对 100 ms、200 ms 两工况按既有独立定义复算。以 `[2.8, 3.0) s` 为基准区间，计算有符号 20 ms 滑动均值，取窗右端时刻。按计划切除时刻之后首次进入各自基准 ±5% 范围且连续保持至 8 s 的原始采样点确定恢复时刻。
3. 在私有验收环境按既存真值键逐项断言四个时刻均对应相同的原始采样点且时间相等，不插值、不舍入或放宽口径。只报告一致性与缺证项，私有路径、身份标识、摘要、真值及研究材料不入仓。

合成与真实结论分开记录候选、预期、实测证据和未验项。硬条件缺证或不符时报告差异，不得通过，修复后由独立验收方复验。通过前不提交实现，阶段完成后清空本计划，不自动进入下一阶段。
