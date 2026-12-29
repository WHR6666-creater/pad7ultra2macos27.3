# O80 屏幕、触控与键盘盖的联合重放

[实机结果空表](../reports/desk-replay/summary.md) 保留 11 项未知。目标为小米 Pad 7 Ultra 12 GB + 512 GB 的原生 macOS 27.3 / 26C62。主机只读检查没有打开桌面、发送键鼠事件、编程 DPU 或驱动 OLED。没有实测的刷新率、触摸延迟、应用功能或 GPU 合成结果。

## 复算

从工程根目录运行前四条命令只需 Python 标准库。最后一条还需要本地 C 编译器与 clang-tidy。

```text
python -B tools/desk_replay_fixture.py
python -B tools/desk_replay.py
python -B tools/desk_replay.py --input fixtures/desk-replay/synthetic.json --out reports/desk-replay/synthetic
python -B -m unittest discover -s tests -p "test_desk_replay*.py" -v
python -B tools/desk_replay_native.py
```

[离线测试](../tests/test_desk_replay.py) 30 项通过，0 失败、0 跳过。含 250 个固定种子的计数对照、四角四向坐标、Linux 与 WoA 两种合成原始帧的归一结果、跨轮错配、断开与重连。无 refs、无先前输出的独立副本也运行这 30 项。输入无效时退出 2，替换旧报告。退出 0 仅表示输入结构与各项关联有效。记录中仍可能有掉帧、延迟、坐标差异或缺失证据。

[五段合成报告](../reports/desk-replay/synthetic/summary.md) 与 [逐项统计](../reports/desk-replay/synthetic/summary.json) 由同一份[模拟输入](../fixtures/desk-replay/synthetic.json)产生。数值和按键均由[样本程序](../tools/desk_replay_fixture.py)构造，不来自用户行为或平板。程序默认只核对样本，指定 `--write` 时重建两份夹具。

| 合成场景 | 独立观测 | 审计结果 |
|---|---|---|
| P3，亮屏后进入桌面 | 每秒 120 次 TE，120 次触控报告，60 次扫描 | 屏幕按 60 Hz 检查 |
| 切换为 120 Hz | 每秒 120 次扫描，重复上个提交 1 次 | 发现 1 个中间提交未扫描，1 份应用回执引用该提交 |
| 旋转 90°，桌面缩至半宽半高 | 每秒 120 个不同提交，首次触点坐标有意错 1 像素 | 可区分时序与坐标误差 |
| 唤醒后转为 270° | 120 次扫描对应 60 个新提交，旧键盘包先到达 | 分开核算复扫和呈现，盖板在重新确认连接前保持停用 |
| 转为 180° | 扫描记录漏 1 个序号，另有一份完全重复的记录 | 不把采集缺口认定为桌面丢帧 |

## 各环节的证据

- [联合入口](../tools/desk_replay.py) 复用 [GOP 交接核对](../tools/gop_handoff.py)。GOP 使用 3200×2136 原生横向几何及单独的顺时针旋转。完整显存窗口和页大小沿用内存审计规则，保留 `map_authorized=false`。未提供内存记录时只检查布局。提供了实机内存记录时仍需现有内存模块的锁定来源，缺失即阻断。GOP 亮屏、退出 Boot Services、WindowServer 就绪分别标时。
- [时序关联](../tools/desk_replay_scan.py) 从[所锁面板字段](../fixtures/input/panel-timings.json)核对面板选择器和时序。面板编号与系统版本独立。P3 在 60 Hz 模式的 TE 为 120 Hz，见 [MiCode P3 时序](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/panel/dsi_panel_o80_42_02_0a_p3_dualdsi_dsc_cmd.dtsi#L196-L208)。只接受标明来源的 DPU 扫描或硬件 VSYNC。缺少扫描记录时保留未知。与 TE 或触控时刻逐一相同的序列不用于独立佐证。
- [扫描统计 C 核心](../drivers/display/JinghuScan.c) 与 Python 都用首末时间和有效间隔数计算记录频率，单位为千分之一赫兹。同一序号、时间与内容完全相同才允许去重。序号缺口只记录漏采数量。上次提交在相邻扫描再次出现计为重复显示。只有时序无缺口且能对上提交编号时，才按首末扫描之间未出现的提交计跳帧，边界外和最后尚待显示的提交单列。不同提交编号仍可能有相同像素，无法据此确认画面内容或肉眼观感。
- 时间门限为本工具的诊断选择。60、90、120 Hz 各要求至少对应数量的完整周期，每个周期偏差不超过 10%，全段平均周期偏差不超过 2%，不得缺序或重复采集记录。涉及调频或休眠需切段。稳定 120 Hz、按面板预期观测到 TE、每次扫描对应新的连续提交三者齐备才标记本段支持 120 次不同提交。GPU 另查作业编号与完成时序，软件合成、无回执和缺完工时间均不算完整硬件关联。
- [输入重放](../tools/desk_replay_input.py) 使用现有 GT7997F 51×76 正向残差、触点跟踪及 16 位绝对 HID 坐标。先转到逻辑方向，再按同一纵横比分辨率投影到桌面，单独报告 HID 量化和应用观测的有符号坐标误差。触控缺序、键盘盖断开和段末释放未抬起状态。重连或唤醒后需要新连接证据，晚到的旧回执不再匹配。资料及接口限制见[现有输入说明](input.md)。
- 应用回执按同轮、同段、来源、序号和事件槽位匹配，另核对触点 ID、阶段、时间及坐标。可额外关联特定的后续 WindowServer 提交。只对成功匹配的提交计算从输入到首次对应扫描的间隔。统计采用最近秩分位数。无回执保持空值，不推定真实软件已登录、输入文字已保存或请求已完成。

## 脱敏输入约定

[空表](../fixtures/desk-replay/blank.json) 与模拟样本给出完整结构。每个 JSON 最多 2 MiB，单次启动最多 64 段，每个流最多 8192 条，时钟为包含休眠的同一经过时间，单位纳秒。所有记录类型均保持设备未验证。真实输入须另行授权后提供，只保存在 Git 忽略的个人目录。指定输入而未指定输出目录时默认写至 `reports/private/desk-replay/`。不保留文字、账户、屏幕截图、个人标识或原始键盘按键。

1. `kind=observation` 采用与[功耗记录](energy.md)相同的脱敏编号、UTC 时间和两份来源摘要。GOP 与内存使用 `kind=capture`，固件标识等于同一固件摘要。实机段额外要求 `series_sha256`，对 scans、te、presents、touch、cover、receipts 六个流逐一计算 `series_digest`。每个摘要覆盖捕获编号、段号、时间边界和该流内容。摘要只识别配对与内容变化，不能证明真实来源。
2. 段内 `scans` 为 [扫描序号, 时刻, 该段提交编号]，提交编号 0 表示全段未关联。TE 为 [序号, 时刻]。提交为 [从 1 开始的编号, WindowServer 提交时刻, GPU 作业编号, 开始时刻, 完成时刻]。后三项可同时缺失。恢复段用 `suspension_ns` 标记挂起与恢复应答，无法证明深睡，另见[驻留核对](sleep.md)。
3. 触控为 [序号, 时刻, 稀疏残差]。模拟盖板用明确姿态下的 RX68 子集。真实盖板仅允许 `wn8030-redacted-test-v1` 的 [序号, 时刻, 动作, null]，动作限于 `link_open`、`test_down`、`test_up` 或断开、闭盖、错误等停用事件。脱敏状态只代表一个匿名测试键。回执位置 `slot` 从 0 开始，不保存真实按键值。
4. [原生主机复核](../reports/desk-replay/native.md) 同时比对 5 个 C 模块的 GOP、扫描时序、触控、HID 和键盘盖状态。对照包含 15 个事件流、610 个触控批次、45 个 HID 事件和 40 次盖板状态处理。额外 1207 组时序中 739 组接受、468 组按预期拒绝，另查 2 组空指针。已针对首轮分析提示给频率运算增加显式除零防护，arm64 与 arm64e 的 clang-tidy 静态分析复测通过。只用了编译器内建整数类型，未使用 Apple SDK 或链接内核。
