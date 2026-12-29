# jinghu 内存审计

状态 **evaluated** · synthetic

仅离线评估。XNU 接管量与运行期空闲量均为 null，未做设备验证。

来源 offline-example，固件 SYNTHETIC-FW1，输入页长 4096 B。
声明安装量 12,884,901,888 B，描述符交集并集 4,173,824 B（3.9804688 MiB，0.003887 GiB）。

| 页长 | Bank0 B | Bank1 B | Bank2 B | 交接候选 GB | 交接候选 GiB | 距 10 GiB 差 MiB | 距 11 GiB 差 MiB |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 4096 | 999,424 | 2,068,480 | 0 | 0.003068 | 0.00285721 | 10237.0742188 | 11261.0742188 |
| 16384 | 999,424 | 2,048,000 | 0 | 0.003047 | 0.00283813 | 10237.0937500 | 11261.0937500 |

## 排除与依据

- [0x2000000, 0x2000607) live-dtb（metadata:dtb）
- [0x2000000, 0x2001000) efi:boot-data（efi:4:0x8）
- [0x2001000, 0x2001180) live-efi（metadata:efi）
- [0x2002000, 0x2002fff) memreserve（dt:reserve-map）
- [0x2003000, 0x2004000) TEE+no-map+reserved-memory（dt:/reserved-memory/tee-memory@2003000）
- [0x2004000, 0x2006000) CMA+DMA+linux,cma-default+reserved-memory+reusable（dt:/reserved-memory/cma@2004000）
- [0x2006000, 0x2008000) dynamic+DMA+reserved-memory+reusable（dt:/reserved-memory/graphics）
- [0x2008000, 0x200a000) framebuffer（dt:/chosen/framebuffer@2008000）
- [0x200a000, 0x200b000) unknown-physical-reg（dt:/unknown@200a000）
- [0x200b000, 0x200c000) loader（metadata:live）
- [0x160001000, 0x160003000) initrd（dt:/chosen）
- [0x16000a000, 0x16000b000) firmware（dt:/bus@0/firmware@0）
- [0x160018000, 0x16001a000) efi:runtime-data+runtime（efi:6:0x8000000000000008）
- [0x16001a000, 0x16001b000) efi:conventional+runtime（efi:7:0x8000000000000008）
- [0x16001b000, 0x16001c000) efi:unknown（efi:2147488308:0x8）
- [0x881000000, 0x881100000) Bank2 未证实所有权（dt:/memory@2000000）

## 证据缺口

- 同次交接与固件所有权未实机核实
- 缺少 XNU 接管与运行统计
- Bank2 无可核实交接授权，全部隔离
