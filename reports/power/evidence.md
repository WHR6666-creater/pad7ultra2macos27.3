# O80 充电与散热依据

目标为华为 HW-200500C02 的 USB-C 固定 PD 或 PPS 至少一种可用，另核 65 W 和 60 W 档。以下是源码和公开样机资料，未连接目标设备。

## 充电路径

- 按 [O80 引用顺序](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_overlay.dtso#L19)，先加载 [MCA 基础层](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_charger_mca_overlay.dtsi#L74)，再应用 [板级配置](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_charger_overlay.dtsi#L67)。两处同名 max_power 原值分别从禁用的 90、67000 改为启用的 120、120000。未用跨层原值推定第三方 PPS 上限。
- O80 声明 1 个主充电泵 sc8577_master 和 southchip,sc660x。静态 sink 表只有 5 V、2 A 的固定项。另有运行时策略 0x31、认证策略节点及 PPS 收尾参数。示例注释、硬件保护阈值与出厂标称功率均不证明接受 65 W，也不足以断言固定表就是最大能力。
- [同板 Windows 接收策略](https://github.com/ayyy7128/O1-WoA-Drivers/blob/b3fec281e2fbdb24ae8d24b7b5734ba7933235fc/drivers/battery/o1batt_core.h#L1140) 排除非固定项，电压上限 5.5 V，输入电流上限 3 A。[华为端](https://www.chongdiantou.com/archives/352093.html)固定 5 V 可供 3 A。与小米静态接收项共同覆盖 5 V、2 A，即 10 W 的资料交集。此 Windows 路径不接受 20 V 或 PPS，不能据此确认 macOS 有相同的充电协商或硬件能力。
- [7S Pro 参考](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringPower/XringChargePumpCore.h#L122) 的 3250 mA 适用于 O81A 双 SC8585，无法直接移用其充电控制。[充电器套装抽测](https://www.chongdiantou.com/archives/357521.html)的随附 C to C 线支持 5 A，用户实际线材仍待核对。另见 [固定 PD 和 PPS 条件](pps.md)。

## 持续散热与日常功耗

[O1 基础定义](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/soc/O1_thermal.dtsi#L573) 的两个热区分别如下。按 [Linux 功率分配器说明](https://docs.kernel.org/driver-api/thermal/power_allocator.html)，sustainable-power 是控制目标温度下的估计值。温区模型不同，不能相加，不能直接用作芯片硬上限。

| 热区 | 源码估计 W | 对应目标温度 °C |
|---|---:|---:|
| soc-thermal | 11.492 | 85 |
| shell-thermal | 26.814 | 35 |

[O80 覆盖](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_thermal_overlay.dtsi#L136)关联 CPU 频率、核心暂停、热插拔与 GPU 降频。以上未证明量产系统加载了相同策略，也不能推断 macOS 功耗墙。

[Notebookcheck 同机型 Android 评测](https://www.notebookcheck.net/The-best-Android-tablet-isn-t-from-Samsung-Xiaomi-Pad-7-Ultra-review.1043674.0.html)的整机测试中，空闲平均 4.8 W，负载平均 11.9 W、最高 15.7 W。另组 150 cd/m² 的 Wi-Fi 浏览为 21 小时 21 分，视频为 21 小时 45 分。各测试条件和供电口径不同，不能相互代换或作为 26C62 预测。

## 办公续航需要的整机预算

[电量计参考换算](https://github.com/ayyy7128/O1-WoA-Drivers/blob/b3fec281e2fbdb24ae8d24b7b5734ba7933235fc/drivers/battery/o1batt_core.h#L490)中，12,000 mAh 单节等效 × 3.87 V 与 6,000 mAh 串联电池组 × 7.74 V 同为 46.44 Wh。只作假设容量，用于反推平均放电预算。实际可用能量、损耗、老化及系统耗电均未测得。

| 期望续航 | 全标称容量 W | 假设预留 10% 后 W |
|---|---:|---:|
| 6 小时 | 7.740 | 6.966 |
| 8 小时 | 5.805 | 5.224 |
| 10 小时 | 4.644 | 4.180 |
| 12 小时 | 3.870 | 3.483 |

预算只用于评价后续记录，不会写入温控器、充电器或系统。见 [功耗实测空表](../energy/summary.md)。
