# jinghu 内存审计

状态 **evaluated** · synthetic

仅离线评估。XNU 接管量与运行期空闲量均为 null，未做设备验证。

来源 shape-regression，固件 emulated-o80，输入页长 4096 B。
声明安装量 12,884,901,888 B，描述符交集并集 12,884,901,888 B（12288.0000000 MiB，12.000000 GiB）。

| 页长 | Bank0 B | Bank1 B | Bank2 B | 交接候选 GB | 交接候选 GiB | 距 10 GiB 差 MiB | 距 11 GiB 差 MiB |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 4096 | 1,605,824,512 | 8,388,534,272 | 0 | 9.994359 | 9.30797195 | 708.6367188 | 1732.6367188 |
| 16384 | 1,605,812,224 | 8,388,526,080 | 0 | 9.994338 | 9.30795288 | 708.6562500 | 1732.6562500 |

## 排除与依据

- [0x0, 0x11400000) 锁定静态上限之外或 DXE 堆（Mu+MiCode 4dccb88119fe）
- [0x11408001, 0x11408002) memreserve（dt:reserve-map）
- [0x20000000, 0x34200000) no-map+reserved-memory（dt:/reserved-memory/display）
- [0x20000000, 0x4a400000) 锁定静态上限之外或 DXE 堆（Mu+MiCode 4dccb88119fe）
- [0x5dc80000, 0x75810000) 锁定静态上限之外或 DXE 堆（Mu+MiCode 4dccb88119fe）
- [0xa0000000, 0xa1100000) 锁定静态上限之外或 DXE 堆（Mu+MiCode 4dccb88119fe）
- [0xb4000000, 0xc0000000) 锁定静态上限之外或 DXE 堆（Mu+MiCode 4dccb88119fe）
- [0x100000000, 0x10c000000) 锁定静态上限之外或 DXE 堆（Mu+MiCode 4dccb88119fe）
- [0x104000000, 0x104000275) live-dtb（metadata:dtb）
- [0x104010000, 0x104010090) live-efi（metadata:efi）
- [0x10c010000, 0x10c020000) dynamic+DMA+reserved-memory（dt:/reserved-memory/dma）
- [0x2ffffe000, 0x300000000) 锁定静态上限之外或 DXE 堆（Mu+MiCode 4dccb88119fe）
- [0x800000000, 0x840000000) 锁定静态上限之外或 DXE 堆（Mu+MiCode 4dccb88119fe）
- [0x800000000, 0x840000000) Bank2 未证实所有权（dt:/memory@0）

## 证据缺口

- 同次交接与固件所有权未实机核实
- 缺少 XNU 接管与运行统计
- Bank2 无可核实交接授权，全部隔离
