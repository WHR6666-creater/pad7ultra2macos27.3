# MT6639 本地锁定来源

只读取公开源码和说明文本，没有读取固件或设备。

| 来源 | 运行速率线索 |
|---|---|
| O80 DTS 声明 | 12000000 baud |
| O80 Windows 项目说明 | UART3 3 Mbps |
| O81A 通用驱动候选 | 默认 4000000 baud，可选 12000000 baud |
| O80 原生 macOS 26C62 | 未知 |

不同系统及阶段的速率线索不能互作同轮协商证据。

| 动态保留 | 容量 MiB | 属性 | 实际地址 |
|---|---:|---|---|
| wifi_mcu_emi | 12 | no-map | 未知 |
| wifi_mem | 27 | no-map | 未知 |
| wifi_page_pool_mem | 84 | reusable | 未知 |

这些节点未用作 DMA 分配依据。合成地址仅用于检查两种地址空间的区间互斥。

| 用途 | 已核对提交与文件 |
|---|---|
| bt | [MiCode/Xiaomi_Kernel_OpenSource · 0b426219 · o80_pad_bt_overlay.dtsi L44](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_bt_overlay.dtsi#L44) |
| wifi | [MiCode/Xiaomi_Kernel_OpenSource · 0b426219 · o80_pad_wifi_overlay.dtsi L165](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_wifi_overlay.dtsi#L165) |
| reservations | [MiCode/Xiaomi_Kernel_OpenSource · 0b426219 · O1_reserved_memory.dtsi L147](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/soc/O1_reserved_memory.dtsi#L147) |
| coexistence | [liang1228/UniXNU-xring-o1-common · 42939304 · XringConnv3ArbiterCore.h L277](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringBt/XringConnv3ArbiterCore.h#L277) |
| uart | [liang1228/UniXNU-xring-o1-common · 42939304 · XringBtUart.cpp L98](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringBt/XringBtUart.cpp#L98) |
| split | [liang1228/UniXNU-xring-o1-common · 42939304 · XringPcie.cpp L121](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringWifi/XringPcie.cpp#L121) |
| completion | [liang1228/UniXNU-xring-o1-common · 42939304 · XringMt6639Core.h L2069](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringWifi/XringMt6639Core.h#L2069) |
| windows | [ayyy7128/O1-WoA-Drivers · b3fec281 · README.md L16](https://github.com/ayyy7128/O1-WoA-Drivers/blob/b3fec281e2fbdb24ae8d24b7b5734ba7933235fc/README.md#L16) |
| linux | [ayyy7128/jinghu-linux · 592599bc · README.md L19](https://github.com/ayyy7128/jinghu-linux/blob/592599bcb171bcc1840cb4dfe0aa0816c29fdad2/README.md#L19) |
