# Bank0 和 Bank2 能给 O80 增加多少内存

**当前可批准的新增量为 0。** 锁定的 Mu 源码把 Bank0 的 1,531.4375 MiB 列入普通内存。先保住这四段，再讨论额外回收。锁定提交与合成样例恰好相同，两者都未测量 XNU 的实际接管量。

按更新后的目标，优先让已有内存稳定可用并尽量接近 10 GiB。按 16 KiB 页的静态候选是 9,994,420,224 字节，等于 9.994420 GB 或 9.30802917 GiB。十进制四舍五入不构成实机达标。[目标与槽位预算](budget/sources.md)列出每缺一段 Bank0 的损失、两种口径及极端假设。三类未获释放证明的区域即使全部计入，经过低区 64 KiB 对齐和最小段筛选，4 KiB 与 16 KiB 仍分别距 10 GiB 差 1.6953125 和 1.703125 MiB。实际还有未知开销。

12 月 29 日增量见 [Mu 动态上限](../../docs/dynamic.md) 与[动态池敏感性](dynamic/pools/summary.md)。新旧静态表逐项一致。没有动态地址时不能从 9.308 GiB 直接扣除 811 MiB 或将上限视为实机量。采用显式 26C62 的社区补丁仍只允许低位窗外接管。[版本证据](../../docs/osdelta.md)

| 计算层次 | 4 KiB | 16 KiB |
|---|---:|---:|
| 物理安装量假设 | 12 GiB | 12 GiB |
| 六段静态描述符并集 | 10,128,646,144 B | 10,128,646,144 B |
| 保留 DXE 堆、按页收缩后的数学候选 | 9,994,428,416 B | 9,994,420,224 B |
| 距 10 GiB 差额 | 708.5703125 MiB | 708.578125 MiB |
| 距 11 GiB 差额 | 1,732.5703125 MiB | 1,732.578125 MiB |
| 目标机固件最终许可 | 未知 | 未知 |
| XNU 接管 / 运行期空闲 | null / null | null / null |

[原始回归](summary.md) · [逐段源码提取与间隙表](source-delta.md) · [描述符及保留区明细](source-delta.json) · [窗口模型](window.json) · [独立实现交叉检查](native.json) · [三重约束反例](linked/summary.md)

[交互核对四段低地址内存](budget/index.html)可分别选择 4 KiB 或 16 KiB、低区段和表项数量。所有组合都只从现有上限扣减。

## 能否达到目标

按 4 KiB 算，Bank0 内尚有 15 段共 554.98828125 MiB 未被这两份静态资料分类。即使全部计入，再加完整 128 MiB DXE 堆也只有 9.97501755 GiB，仍差 25.58203125 MiB。这些间隙可能正用于 DMA、显示、可信执行环境、引导或固件临时分配，缺少许可时全部留空。优先核查最终 EFI 是否仍保留现有四段，以及低地址动态池实际占用。不能把静态 1,531.4375 MiB 再加一次。

Bank2 的起始物理地址是 32 GiB，容量假设为 1 GiB。[O80 MemoryMapLib.c](https://github.com/ayyy7128/Mu-XringO1/blob/4dccb88119fe24788c847506da57f095996b7e79/Platforms/Xiaomi/jinghuPkg/Library/MemoryMapLib/MemoryMapLib.c#L8) 仅在注释中描述保留边界，前方 86.28125 MiB 既无普通内存条目，也无释放证明。把前缀、全部间隙、DXE 堆都加上能得到 10.05927658 GiB，超出 10 GiB 仅 60.69921875 MiB，尚未扣除任何动态或内核开销。该算式只衡量余量。

**11 GiB 在这组固定排除条件下不可达。** 即使错误地放开整个 Bank2、所有未分类间隙和全部 DXE 堆，4 KiB 仍只有 10.97501755 GiB。若将来出现不同固件，必须从原始交接证据重新建模。该结论对其他固件不作外推。

## 一加方案中真正可迁移的部分

1. 先核对 [v0.15.0 解析器](https://github.com/yzddmr6/onepluspad-2pro-macos/blob/c5dee36fa8637bc6b558168fc0609f5ae8750547/boot/darwin/ErhaiMemoryFdt.c#L366) 与 [Python 口径](https://github.com/yzddmr6/onepluspad-2pro-macos/blob/c5dee36fa8637bc6b558168fc0609f5ae8750547/tools/erhai-memory.py#L134)。其 DDR 节点和授权集合分开，检查重叠与越界，叠加固定和运行期保留，保留向外而可用段向内对齐。主窗口用跨度表达，中间空洞独立列出。该板的低高划分、固定内存和启动协议不进入 O80 默认值。
2. [MemoryHandoff.inc](https://github.com/yzddmr6/onepluspad-2pro-macos/blob/c5dee36fa8637bc6b558168fc0609f5ae8750547/boot/darwin/MemoryHandoff.inc#L73) 最后再与 EFI 相交。一加在特定条件允许回收引导服务和加载器页。O80 的 FDT 副本就可能存在 BootServicesData，故当前保留全部此类页以及运行时、ACPI、不可识别或没有回写能力的页。
3. [v0.17.0](https://github.com/yzddmr6/onepluspad-2pro-macos/blob/8ba1bacd308cd8c9f370867ffa0f331450a854c4/boot/darwin/ErhaiMemoryFdt.c#L208) 抽离结构令牌读取，增加 I²C 设备查找和电量计相关测试。Python 更换板配置入口，physical_layout 的语法树一致。两版 MemoryHandoff.inc、抽查的三项内存补丁和测试 oracle 均同字节。不能据此认定两个系统二进制等价。[文件差异](oneplus-diff.json)
4. 在本机直接编译两版未修改的 ErhaiMemoryFdt.c，各自与对应 Python 及独立区间算法比较。固定保留回调只提供合成区间。每版 128 个正常 DTB 的 banks、main、outside、excluded 逐段吻合，128 个截断输入被 C 拒绝。未运行第三方安装脚本、硬件初始化和用户态载荷。[重放记录](erhai-replay.json)

## DarwinBoot 到 pmap 的约束

- [WindowSize.h](https://github.com/UniXNU/DarwinBoot/blob/e27fa7b0708023282b7bc9850e2b913efe96b51c/DarwinBootPkg/Driver/WindowSize.h#L6) 将输入限制为 256 MiB 至 16 GiB，步长 2 MiB。[DarwinBoot.c](https://github.com/UniXNU/DarwinBoot/blob/e27fa7b0708023282b7bc9850e2b913efe96b51c/DarwinBootPkg/Driver/DarwinBoot.c#L1185) 的自动高窗口按 32 MiB 块取整。示例使用合成镜像布局 128 MiB、链接偏移 0、保守窗外筛选。主窗口跨度为 8000 MiB，头部需连续留出 253 MiB，其中早期表预留 125 MiB。预留空间用于容纳早期分配，和下列页表费用可能重叠，不能相加重复扣减。
- [MemoryWindow.h](https://github.com/UniXNU/DarwinBoot/blob/e27fa7b0708023282b7bc9850e2b913efe96b51c/DarwinBootPkg/Driver/MemoryWindow.h#L343) 可以列出主窗口两侧的范围，但[所锁测试版内核补丁](https://github.com/UniXNU/UniXNU/blob/988d8affbe863b62a4101cef5164b8acfd1e555e/profiles/os/macos-27.3-26C5035r/patches/xnu-12377/window-outside-memory-adoption.patch#L375) 只接受低于主起点且在 DRAM 声明中的额外范围。最多 64 段，按页表 twig 边界扩张后的覆盖跨度最多 4 GiB。配置脚本把窗内排除表限定为 1–4096 槽，窗外为 1–64 槽。早期窗口模型遇槽不足直接阻断。新[双表回放](../boot-session/oracle.md)单独复算合并排除段和按大小保留低区段的规则。[正式版候选的低区算法对照](../boot-session/xnu-ranges.md)和[拒绝、接管及报表口径](../../docs/outside-native.md)使用同轮输入。本工程保守子集对两张表分别最多检查 64 槽，不覆盖全部 4096 槽的配置范围。未启用回收启动服务、启动图尾部或其他设备资源的选项。
- 合成基线下，四段 Bank0 可满足低地址几何条件。Bank1 既定起点到 Bank2 末端跨 28.8125 GiB，超过 16 GiB。即便跨过上限也不能将稀疏物理跨度直接当内存。访问这段 Bank2 至少涉及 36 位物理地址，CPU 支持本身不能证明设备的 DMA 能力。要重新核实 SMMU、缓存一致性、别名、活跃映射及归属。
- [XNU pmap_data.c](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm/pmap/pmap_data.c#L637) 对每个覆盖页分配 8 字节指针和 2 字节页属性。补丁另加一位窗外有效标记。按主窗口与扩张后的低地址跨度估计，4 KiB 对应 27,229,568 B，16 KiB 对应 6,820,352 B。仅这三项，尚不含 vm_page、完整多级翻译表、映像、驱动和运行时占用。
- 一加补丁把其早期的 16 段上限改为 128，且在拒绝一页后仍尝试后续页。选定的主线补丁遇保护失败会放弃该段剩余部分。这里没有移植探测策略，也没有对物理页做任何读写。仅用离线区间和状态模拟可达性。

## 容量和可用量的区别

[VM 统计判读](../../docs/vm-display.md)另核不同版本的字数、字段覆盖与缓存。预读页已计入空闲页，不能重复相加。内核受管总量、报表增量、应用可分配量、开机空闲和一段时间后剩余容量分别保留。合成记录能核算这些字段，不能替代稳定负载实测。

## 复核边界

[格式说明](../../docs/memory.md) 记录字段与错误。合成端到端反例故意把全部 12 GiB 都标成 EFI 普通内存。静态上限仍排除 DXE 和 Bank2，再扣除一字节保留碰到的整页及 64 KiB DMA 区。该测试只能证明筛选规则正常工作。