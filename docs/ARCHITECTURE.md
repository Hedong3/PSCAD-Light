# PSCAD Light 架构概览

```text
PSCAD 工程 → `.pscad-light/runs/` 独占副本 → 官方 SDK → Capture 记录阶段和事件 → `.pscad-light/experiments/` job.json
                                                         ↓ 本地 publish
可信笔记修订 → note.json → record 摘要 → 作业 blob → 快照、日志、编译件、原生输出
```

- [record.py](../src/pscad_light/record.py)：只记录调用方传入的事实与事件。每次请求占用独立目录，断连先查原请求号，终态、输入版本和输出完整性分别核对。
- [store.py](../src/pscad_light/store.py)：将笔记绑定到已终结的实验记录，更新时校验上一修订摘要并原子替换。
- [__main__.py](../src/pscad_light/__main__.py) 与 [review.py](../src/pscad_light/review.py)：CLI 与只读 stdio MCP 共用同一套只读查询核心。`serve-project` 按当前工作目录定位工程旁的多份笔记，`serve <archive> <pin>` 提供单笔记独立复查入口。
- [native.py](../src/pscad_light/native.py)：按 PGB 顺序和时间轴核对原生 `.inf/.out` 分片。缺件或冲突时保留局部读数，仅在归属成立时把波形归到该作业名下。
- [freeze.py](../src/pscad_light/freeze.py)：旁路脚本冻结工具，仅复制显式声明的入口、模块和配置到 `.pscad-light/freeze/experiments/`，以 `manifest schema_version=1` 记录摘要、输入与参数口径；`verify` 只读核对文件摘要与关联键，不执行脚本、不加载 SDK、不把源码写入 `.blob`。
- [discovery.py](../src/pscad_light/discovery.py)：工程侧只读案例发现入口（`pscad-light list`），枚举 `.pscad-light/` 下的案例目录与既有实验记录，返回稳定 JSON 的上下文、来源与状态，不执行脚本、不建索引、不扫工程外目录。

## 工程侧科研布局

以单个 `.pscx`、`.pswx` 或 `.pslx` 文件为根时，默认侧目录是同一父目录下的 `.pscad-light/`：

- `scripts/`：研究脚本
- `experiments/`：Capture 请求记录及 `note.json` / `.blob`
- `runs/`：SDK 独占副本、编译与原生输出
- `manifests/`：输入依赖清单
- `reports/`：绘图与分析结果

路径解析拒绝多工程目录歧义、符号链接 / reparse path、原工程直接写入和嵌套输入副本。显式 `base`、`archive` 或 `serve` 参数仍按传入路径读取。

## X4 实测注意事项

- 读取或枚举对象期间也可能触发 PSCAD 脏标志；保存前须核对整个 Case 的待存范围，重开后重新获取对象和邻件。编译或运行可能自动写盘，需对照派发、求解开始与结束时的输入。
- 替换元件后应逐条确认旧线消失、新端点与未改对象完整；读到波形不能证明界面图表轴引用正确。
- 线路报告同样使用 `.out` 后缀，复查应先看索引和全片摘要。重名通道按实例和列定位，单位缺失时保留未知，电气意义由工程师或 AI 判断。

[使用指南](GUIDE.md)
