# 小米 Pad 7 Ultra 的固定 PD 和 PPS

**只读适配已在主机验证。实机工作、协商功率和电池端功率均未知。** 设备为 O80，主配置 16 GB + 1 TB，回归配置 12 GB + 512 GB，系统为原生 macOS 27.3 / 26C62。充电器为华为 HW-200500C02，限定 USB-C 口。当前没有向控制器、充电泵或电池写入的代码。保持原厂保护与降档策略。

## 阅读结果

- [五档兼容表](../reports/power/compatibility.md)与[每一档的测试点](../reports/power/compatibility.json)分别呈现档位和实机未知项。[只读协议结果](../reports/power/pps.md)列出两个额定 65 W 路径。
- [充电与功耗来源](../reports/power/evidence.md)列出配置引用顺序、静态接收项、充电泵、散热估计和整机放电预算。[10 个实机场景](../reports/energy/summary.md)目前保持空白。
- [字节级重放](../reports/power/sop.json)、[C 与 Python 对照](../reports/power/native.json)均使用合成记录。

## 证据边界

[华为规格](https://consumer.huawei.com/cn/accessories/supercharge-max-100w/specs/)将 PD 和 PPS 列在 USB-C。按[该型号实测](https://www.chongdiantou.com/archives/352093.html)，固定 PD 有 5、9、12、15 V 各 3 A 及 20 V 3.25 A。PPS 公布的可调区间是 3.4–21 V、最高 3.25 A。兼容表对 PPS 取上述五个电压作为测试点，接收其余满足约束的电压。没有该实测样品原始限功率位与 PDP，不能把 21 V 乘 3.25 A 当作可持久输出。

[O80 的静态接收表](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_charger_overlay.dtsi#L434-L440)只有一个固定 5 V、2 A 项。PPS 示例在注释中，不能作为有效项。其他策略节点可能在运行时改变结果。[同板 Windows 的接收逻辑](https://github.com/ayyy7128/O1-WoA-Drivers/blob/b3fec281e2fbdb24ae8d24b7b5734ba7933235fc/drivers/battery/o1batt_core.h#L1140-L1166)仅筛固定 5 V，电压检查上界为 5.5 V、电流上限为 3 A。对照双方资料，**5 V、2 A 为共同覆盖的基础档位**。要判断是否实际协商固定 PD，还需要看到完整报文。只有 VBUS 5 V 或电量图标无法区分普通 Type-C 供电和固定 PD。

- 先验收固定 PD、PPS 中至少一种在同一硬件和固件组合下反复稳定充电。
- 固定 PD 或 PPS 的 20 V × 3.25 A 均可作为 65 W 档位证据。超出 3 A 要有 [5 A 线材电子标记](https://www.usb.org/sites/default/files/USB%20Type-C%20Spec%20R2.0%20-%20August%202019_0.pdf#page=37)。随附线材的[公开抽测](https://www.chongdiantou.com/archives/357521.html)不能替代用户线材身份。
- 20 V × 3 A 为 60 W 的另一项检查。12 V × 5 A 超出此充电器公布的两种 USB PD 档位。UFCS、USB-A、小米原装 120 W 分开处理。本阶段不接入 UFCS。
- 充电器功率、完成协商的电压和电流、持续 USB 输入、电池充入、整机耗电分别核对。温控介入、电量接近充满、边充边用时不能以实际读数低于铭牌判定协议失败。没有把任何一次握手当成稳定功率的证明。

## 板级代码

| 文件 | 作用 | 仍缺 |
|---|---|---|
| [JinghuPps.c](../drivers/power/JinghuPps.c) | 独立解析 SPR 固定 PDO 和 PPS APDO，核对已保存请求的对象编号、字段分辨率、线材和 PDP | 真实控制器记录 |
| [JinghuCharge.c](../drivers/power/JinghuCharge.c) | 保存一次连接中的能力、请求、接受、供电就绪及测量状态，拒绝跨轮和缺事件 | O80 原生系统上报入口 |
| [JinghuPdCapture.c](../drivers/power/JinghuPdCapture.c) | 从已脱敏的单段 SOP 字节流独立重建协商，核对角色、长度、消息次序和重复项 | 实机时间同步与原始采样依据 |
| [o80_power.py](../tools/o80_power.py) | 分层核对 MiCode 源码并与 Windows、O81A 资料对比 | 正式系统及生产硬件的实际策略 |

参考 [O80 Windows 接收格式](https://github.com/ayyy7128/O1-WoA-Drivers/blob/b3fec281e2fbdb24ae8d24b7b5734ba7933235fc/drivers/battery/o1batt_core.h#L1382-L1408)、[O1 公共层](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringPower/XringPdSinkCore.h#L10-L17)以及 [Linux 的 USB PD 字段约定](https://github.com/torvalds/linux/blob/master/include/linux/usb/pd.h#L499-L546)。没有复用另一机型的控制寄存器写入、双泵切换或授权流程。

[C++ 调用检查](../tests/native/power_consumer.cpp)在 Windows 连接 C 接口，并在 ARM64 与 arm64e 目标下检查结构大小、对齐及成员偏移。它没有链接 XNU 或 Apple SDK。另对 881 个 PPS 电压坐标、100 个电流坐标、4 种线材及限功率假设逐项比对两个实现，共 352,400 次。这里包括大量越界与未知状态，用于检查拒绝路径，不能当作充电器提供的合法档位数量。

状态机接受独立脱敏连接编号、连续的本地记录序号和一次充电状态变化。此序号与线上 3 位消息编号分离。协议拒绝会清除候选，等待新的协议证据。断开、角色丢失、超时、复位及能力更新清除旧功率。保护事件会锁住结果，复位或重接本身不能解除，须看到独立的保护解除记录、完整新能力及新协商。数据缺口或无效输入会拒绝该段。该代码只解释已有事实，不产生物理动作。

## 报文与记录格式

[示例](../fixtures/power/synthetic-fixed-5v.json)中的 `trace.sop_hex` 是离线分析使用的规范化记录。每个分组由一个计数字节、一个 SOP 类型字节、两字节小端消息头和 0 至 7 个小端对象组成。计数包含 SOP 类型，不包含计数字节。规范化输入已移除 CRC，工具不证明线路校验。仅接受单次连续的 Source Capabilities、Request、Accept、PS_RDY，允许完全相同的相邻重传。支持 PD 2.0 固定和 PD 3.0 固定或 PPS 子集。带扩展格式、跨协议版本、缺包、控制器复位、协商中止及其他混合流需独立核实，不能直接提升为成功。PPS 的后续重协商需分段。静态档位通过不表示已实现硬件保活。

`trace.energy_sha256` 绑定同一份功耗对象的排序紧凑 JSON，`log_sha256` 与 `firmware_sha256` 绑定同一轮脱敏记录和固件。摘要只能检查一致性。所有充电读数均来自输入，未以协议功率补值。同一协议至少两份不同日志、相同固件、每次有正 USB 输入与电池净充入，才标为有重复正向记录。该筛选是测试设计，仍须人工评估时长、温度、实际电量、电缆和重连情况。两个协议各一条记录不会合并成同一协议的重复验证。

已授权导出的脱敏副本保留在工程私有目录。当前无实机，不要求任何平板操作。模板和示例不含设备序列号、账号、令牌或实机日志。

## 复核命令

在工程根目录运行以下命令。普通测试只需标准库，源码对照还需要已锁定的公开文本，本机原生对照使用 MSVC。

```powershell
python -B tools/pps_audit.py
python -B tools/charge_paths.py
python -B tools/pd_capture.py
python -B tools/pd_capture.py --input fixtures/power/synthetic-fixed-60.json
python -B tools/o80_power.py
python -B tools/power_native.py
python -B tools/analyze_drivers.py
python -B -m unittest discover -s tests -p test_charge_paths.py
python -B -m unittest discover -s tests -p test_pps.py
python -B -m unittest discover -s tests -p test_pd_capture.py
```

[五档表回放](../tools/charge_paths.py)的 `--input` 可以一次读入多份已导出的记录。结果仅保留于 `reports/private/power`。字段或来源矛盾时拒绝并覆盖本次旧结果，未知功率不补填。人工构造输入的功率读数只用于验证数据通道彼此独立。

## 区分给平板充电和向外供电

部分连接中，平板可能充当供电端。参考 [O1 Windows 驱动的电源方向判断](https://github.com/ayyy7128/O1-WoA-Drivers/blob/53150394898eae71ee6b1f9ccfbd0fa515a479e2/drivers/battery/o1batt_core.h#L899)，[回放工具](../tools/bringup/direction.py)把控制器方向、角色和外部表计分开。只读取已有记录。显示输出模式本身不能判断电流方向。已逐项对照 16,384 组状态组合和六种合成会话，见[核验结果](../reports/bringup/direction.json)。

`python -B -m tools.bringup.direction --check` 可在无硬件时复查。另有同次脱敏记录时，使用 `--session` 和 `--direction` 分别指定会话和方向文件。方向文件需要如下字段。

- `schema` 为 `o80-power-direction-1`。另有与会话一致的 `kind`、原始会话字节的 `session_sha256` 和按表计采样顺序排列的 `rows`。
- 每行的 `sequence`、`generation`、`begin_ns`、`end_ns`、`exchange_sha256` 必须与对应区间一致。状态布尔量为 `controller_valid`、`pd_initialized`、`boost_active`、`boost_gpio` 和 `dp_mode`。另附两个字节字段 `cc_status`、`charger_status` 和 32 位 `pd_flags`。缺失状态可写 `null`。
- `power_role` 取 `source`、`sink` 或 `unknown`。`meter_flow` 取 `into_tablet`、`out_of_tablet`、`idle` 或 `unknown`。

如出现反向供电迹象或角色冲突，当前合同及这次连接后续的合同都不能用作充电证据。缺乏关键状态时单独标明证据不足。即使方向一致，也只说明该区间可以继续分析，不证明 65 W、长期功率或电池净充电量。
