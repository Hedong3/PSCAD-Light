# SDK 编辑、保存、重开与运行

以下示例中的 `p` 是调用者在新实例取得的 Case，编号和字段必须来自当次模型。

```python
target = p.user_cmp(canvas, iid)
before = target.get_parameters()
neighbor_before = p.user_cmp(canvas, nearby).get_parameters()
target.set_parameters(**change)
actual = target.get_parameters()
neighbor_after = p.user_cmp(canvas, nearby).get_parameters()
```

逐字段核对请求、实际值、单位和邻件。读取列表也可能改变 dirty。表格导入当场读回的值可能在保存重开后回退。删线前记录端点、同点标签和邻件，执行后核对完整存活集合。线仍在而标签消失时停止，不继续写盘。共享定义要区分调用实例。

确认整个 Case 待存范围且获得授权后仅调用一次 `p.save()`。核对命令回执和磁盘差异，退出后用新进程重开并重新取得对象。不要编辑 XML。只交付模型时到此即可。

运行须独立授权。X4 可能在 build 或 run 时自动写盘，失败也可能改文件。保留独立版本并在空输出目录派发一次。用 Capture 记录请求、设置、输入清单、进程、事件和原生分片。`run` 返回 `None` 不能证明成功。断开后用 lookup 查原请求，未知时不重发。对比 `dispatch`、`solver_start_disk`、`after` 与生成的编译输入，分别写出实测、推断和缺证。按 PGB 编号核对原生索引和时间，单位缺失时保持空白。

复用求解时使用新请求、新独占副本和空输出位置。读回值与请求相同可跳过 setter，只覆盖同值分支。分别核对 SDK 保存后重开所见值与本次编译输入所用值。按新作业的原生索引核对实例、PGB 编号和分片列，避免沿用旧列号或按同名通道认领。分别核对求解终态、各阶段输入变化和波形归属。

## 高频 SDK 与建模避坑速查

- 常用 `master` 元件定义名：`source_1`、`source3`、`resistor`、`inductor`、`capacitor`、`ground`、`ammeter`、`voltmetergnd`、`datalabel`、`pgb`（仍以当次模型 `defn_name` 与实测为准）。
- PSCAD 5.x 中 `PlotType` 默认可能为 `"NONE"`，需要原生波形输出时须显式设为 `"PSOUT"` 或 `"OUT"`。
- Windows 环境变量 `NoDefaultCurrentDirectoryInExePath` 可能导致静默崩溃，启动/求解前核查并避免异常设置。
- 连线禁止横穿元件本体以防隐式短路；连线后核对端点坐标、同点标签与邻件连通性。
- 串联元件（电阻、电感、电容、电流表等）须核查 `orient` 朝向与端口方向，避免反接或悬空。
- X4 与 5.x 常见 API（项目/画布/参数读写及返回值）存在差异；不确定时先在 `repl` 中用 `dir(obj)` / `inspect.signature(...)` / `c.parameters()` 实测，勿跨版本硬套签名。
