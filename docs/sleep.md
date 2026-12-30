# O80 休眠与唤醒证据复核

[16 GB 空表](../reports/sleep/o80-16/summary.md)与[12 GB 空表](../reports/sleep/summary.md)中，深睡驻留、唤醒延迟及九项恢复检查均未知。当前只完成了[主机端记录审计](../tools/sleep_audit.py)，板上休眠、时钟恢复和各外设驱动仍待验证。工具不调用睡眠、唤醒、时钟、传感器或无线接口，不读取主机配置。

## 本地源码依据

| 锁定快照 | 得到的线索 | 采用范围 |
|---|---|---|
| [jinghu-linux 的 README 第 22 至 28 行](https://github.com/ayyy7128/jinghu-linux/blob/592599bcb171bcc1840cb4dfe0aa0816c29fdad2/README.md#L22-L28) | 作者说明电源键可切换亮灭屏，因唤醒可能卡住而禁用该版本的深睡 | 将仅熄屏、深睡驻留、收到唤醒信号和恢复运行分别记录。这里的 S3 是上游文档用词，不据此认定 O80 在 XNU 下支持同名状态。 |
| [MiCode O80 显示 overlay](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_display_overlay.dtsi#L325-L335) | mldo8、hldo9 声明挂起时保留供电 | 面板状态与可见新帧分两项。电源保持、扫描恢复、120 Hz 和硬件合成需分别验证。 |
| [MiCode O80 Wi-Fi overlay](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_wifi_overlay.dtsi#L15-L32) 与 [蓝牙 overlay](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_bt_overlay.dtsi#L41-L46) | 无线侧有独立的唤醒及睡眠信号声明 | 分开核对 Wi-Fi、蓝牙链路及有效数据。结合[无线仲裁模型](radio.md)复核硬件交接，蓝牙出现本身不能证明键鼠已恢复。 |

只查阅本地已有公开文本。下列事件名称、计数和顺序约束是本工程设计的离线记录格式。尚未确认 O80 具有对应的驻留计数接口，未从 DTS 推断寄存器写法、睡眠指令、供电时序或唤醒源配置。

## 可复算结果

在工程根目录执行以下命令，仅使用标准库及本地工程模块。

```text
python -B tools/sleep_audit.py
python -B tools/sleep_audit.py --input fixtures/sleep/synthetic.json --energy fixtures/sleep/energy-synthetic.json --out reports/sleep/synthetic
python -B -m unittest discover -s tests -p "test_sleep_*.py" -v
```

默认读取[休眠空表](../fixtures/sleep/blank.json)与[功耗空表](../fixtures/energy/blank.json)，生成[机器可读空表](../reports/sleep/summary.json)。第二条命令以[模拟事件](../fixtures/sleep/synthetic.json)和[模拟功耗](../fixtures/sleep/energy-synthetic.json)生成[独立回归报告](../reports/sleep/synthetic/summary.md)及[分项结果](../reports/sleep/synthetic/summary.json)。输入格式和配对有效时退出 0，包括保留了异常或缺失恢复项的记录。结构、同轮性或次序冲突时退出 2，覆盖旧结果并保留错误类别。

[回归](../tests/test_sleep_audit.py)共 21 项，21 通过、0 失败、0 跳过。另用固定种子打乱 200 次恢复事件，按各项必要的先后关系独立比较。七轮合成样本故意采用相同放电功率，区分出一轮仅熄屏、一轮浅睡和五轮深睡驻留。五轮中，两轮恢复证据齐全，三轮分别缺鼠标事件、缺恢复应答、连续时钟停走。合成时长和功率不用于设备估计。

## 同轮记录方式

1. 先用[能耗审计器](energy.md)验证配套功耗文件，保持同一 O80 规格（16 GB + 1 TB 或 12 GB + 512 GB）、原生 ARM64 XNU、macOS 27.3 / 26C62 及原厂保护策略。两文件的 `kind` 一致，只允许空表、合成或待人工复核。每个文件至多 2 MiB。只有另行获得授权后才能提供实机数据。真实文件及报告分别留在 Git 忽略的 `private/`、`reports/private/`，自定义输入未指定输出目录时默认使用 `reports/private/sleep/`。
2. 只有功耗文件中 `screen_off` 及 `deep_sleep` 的记录参与配对，每条恰好对应一个睡眠事件序列。两侧相同的 `capture_id`、功耗窗口起点 `at_utc`、固件摘要、联合脱敏日志摘要和每条事件的记录编号必须一致。另核对 `energy_run_sha256`，其输入是按键排序、无额外空白、未转义中文的 UTF-8 单条功耗 JSON。真实来源的同一时间与日志、固件摘要组合不可重用。摘要仅用来发现错配，无法证明数据或来源真实。
3. 每轮从 `baseline` 开始，记录连续时钟与各项功能是否已确认可用，随后为 `panel_off`。仅熄屏使用 `dark_active`。浅睡与深睡要求 `suspend_request` 后另有 `shallow_enter` 或 `deep_enter`。进入事件与 `wake_signal` 两端均要有独立的累计浅睡、深睡计数和千分比电量。功耗记录的零点对齐进入时刻。全段长度、首末电量和深睡驻留字段要一致。混合状态须分段，缺少计数或证据矛盾的归类均被拒绝。
4. 事件使用包含挂起时间的相对毫秒时钟，首事件为 0。输入顺序必须与时间一致，同毫秒保留原始先后。浅睡或深睡收到唤醒信号后，只有出现 `resume_ack` 才能将后续功能记录归入这轮恢复。若记录停在唤醒信号，仅保留驻留和信号，不填写恢复延迟。仅熄屏无需系统恢复应答。
5. 面板恢复后须有可见新帧，Wi-Fi 连通后须有成功传输，蓝牙连通后分别核对键盘输入和鼠标移动。另核对键盘盖和独立连续时钟。不规定这些独立分支彼此的完成顺序。没有睡前基线、缺少恢复观测和明确观测到失败分别记录。功能只保留布尔值，不保存按键、账号、设备地址、会话、网络名称或正文。
6. 时钟偏差按独立连续时钟的前后增量减去事件时钟经过时间。当前在整数毫秒口径下做严格相等检查，任何偏差都保留，真实时钟误差和时间基准仍需独立校准。系统应答延迟和各外设的首个记录时刻分别计算，不能代替可交互桌面的延迟。

| 进入证据 | 浅睡计数增量 | 深睡计数增量 | [功耗记录](../tools/energy_audit.py)中的场景 |
|---|---:|---:|---|
| 仅熄屏 | 0 | 0 | `screen_off` |
| 浅睡 | 整段时长 | 0 | `screen_off`，另由事件识别浅睡 |
| 完整深睡驻留 | 0 | 整段时长 | `deep_sleep` |

深睡计数覆盖整个配对窗口、唤醒源明确、已返回系统、九项恢复记录齐全才记为一条完整记录。少于两条时另标缺少重复记录。所有报告均保留 `device_verified=false`，即使有重复记录也需人工核查可复现性、驻留定义、同轮证据和实际硬件行为。
