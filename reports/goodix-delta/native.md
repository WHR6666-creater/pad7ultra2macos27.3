# 已审阅的 Goodix 解析器主机对照

只在主机编译锁定的 MIT 解析文件 jh_frame.c、jh_info.c。输入由本地合成数据和仅复制内存的替身提供。没有编译 SPI 文件、运行上游脚本、读取固件或发出设备指令。

| 检查 | 数量 |
|---|---:|
| accepted_coordinate | 21 |
| accepted_header | 9088 |
| accepted_info | 252 |
| coordinate_checks | 228944 |
| local_container_decisions | 10 |
| local_decoded_matrices | 7752 |
| memory_views | 6 |
| native_exact | 20672 |
| native_one_pixel | 10336 |
| peer_isolated_contacts | 3876 |
| rejected_coordinate | 1100 |
| rejected_header | 56453 |
| rejected_info | 756 |
| slot_transitions | 9 |

本地 JinghuRaw、JinghuThp、JinghuHid 在单独的主机库中解码 Linux 字段和 WoA 整帧。两种表示各对照四个方向的单点矩阵与同名仓库的坐标快照。逐点重新开始跟踪，量化差仅适用于均匀合成网格。
实机模式及配置编号均未知。

## 核过摘要的公开文本

- [units · L136](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/drivers/Goodix/jh_frame.c#L136)
- [metadata · L17](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/drivers/Goodix/jh_info.c#L17)
- [transport · L35](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/drivers/Goodix/jh_spi.c#L35)
- [dts · L24](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/dts/jinghu.dts#L24)
- [modes · L1](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/fixtures/goodix.json#L1)
- [test_finger · L1](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/tests/touch_test.c#L1)
- [test_info · L1](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/tests/info_test.c#L1)
- [licensing · L3](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/THIRD_PARTY.md#L3)
- [legacy · L9](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/tools/goodix.py#L9)
- [android · L1539](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xiaomi-modules/touch_driver/o80/goodix_ts_core.c#L1539)
- [constants · L78](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xiaomi-modules/touch_driver/o80/goodix_ts_core.h#L78)
- [receiver · L1266](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xiaomi-modules/touch_driver/o80/goodix_brl_hw.c#L1266)
- [tilt · L1311](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xiaomi-modules/touch_driver/o80/goodix_brl_hw.c#L1311)
- [finger_release · L1389](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xiaomi-modules/touch_driver/o80/goodix_brl_hw.c#L1389)
- [pen_release · L1400](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xiaomi-modules/touch_driver/o80/goodix_brl_hw.c#L1400)
- [pen_axis · L1471](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xiaomi-modules/touch_driver/o80/goodix_ts_core.c#L1471)
- [raw_selection · L4241](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xiaomi-modules/touch_driver/o80/goodix_ts_core.c#L4241)
- [bus · L275](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xiaomi-modules/touch_driver/o80/goodix_brl_spi.c#L275)
- [build · L13](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xiaomi-modules/touch_driver/o80/Kbuild#L13)
- [board · L461](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_overlay.dtso#L461)
- [windows · L17](https://github.com/ayyy7128/O1-WoA-Drivers/blob/b3fec281e2fbdb24ae8d24b7b5734ba7933235fc/drivers/touch/goodix_7997f_jinghu/o1touch.c#L17)
- [linux · L5](https://github.com/ayyy7128/jinghu-linux/blob/592599bcb171bcc1840cb4dfe0aa0816c29fdad2/rootfs-overlay/etc/jinghu-touchd.conf#L5)
