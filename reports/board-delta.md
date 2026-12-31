# O80 板级差异与复用边界

**设备构建 blocked**。主配置为 16 GB + 1 TB O80，回归配置为 12 GB + 512 GB O80、原生 macOS 27.3 / 26C62。表中链接定位到实际读取的提交和行号。仅源码和作者记录，无本机实测。

## 同板补充核对

[增量锁](../tools/bringup/o80.lock.json)保留 9 个 P0 与 2 个关联分支的本次观察，不修改最初 [repo-lock](../repo-lock.json) 和已验证的构建输入。另取 [Boot 140](https://github.com/ayyy7128/UniXNU-jinghu/tree/f9be44617367833b23cf505d06498d66ef479158) 的源码对照。其系统是 26C5035r，本文目标仍为 26C62。

| 同板证据 | 采用范围 | 仍需核实 |
|---|---|---|
| [根兼容字符串](https://github.com/ayyy7128/UniXNU-jinghu/blob/f9be44617367833b23cf505d06498d66ef479158/dts/jinghu.dts#L14-L33) | 只读识别 O80，完整匹配每个字符串 | 真实 16 GB 版的内存范围和固件交接 |
| [显示控制](https://github.com/ayyy7128/UniXNU-jinghu/blob/f9be44617367833b23cf505d06498d66ef479158/drivers/JinghuDisplay/JinghuDisplayPerf.cpp#L176-L222) | 双侧确认和保留亮度，原厂 P1/P2/P3 限值优先 | 目标机面板版本、实际扫描率和切换耗电 |
| [八功放校准顺序](https://github.com/ayyy7128/UniXNU-jinghu/blob/f9be44617367833b23cf505d06498d66ef479158/drivers/JinghuAudio/JinghuAudio.cpp#L904-L949) | 对照 WoA 和 MiCode，独立实现 PCM 分槽并逐颗要求保护 | 硬件校准、音频服务、杜比渲染和授权 |
| [参考分区配置](https://github.com/ayyy7128/UniXNU-jinghu/blob/f9be44617367833b23cf505d06498d66ef479158/board.toml) | 不复用起止位置，另设[澎湃保留 256 GB 的双系统核验](../docs/dual-boot.md) | 所有权、恢复路径、真实容量与合法启动条件 |

## 原始证据

可以直接引用仅指事实和声明。现有原型为独立实现，部分上游只在主机对照程序中编译。判断不用文件数或百分比。

| 模块 | 分类 | 依据及机型 | 结论 | 仍待核实 |
|---|---|---|---|---|
| 设备身份 | 可以直接引用 | [Xiaomi_Kernel_OpenSource · 0b426219 · L11](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad.dtsi#L11) O80 | 板型、根节点 cells 和产品选择宏已核对 | 同次固件的板号、SKU 和批次 |
| Format 2 | 可以直接引用 | [UniXNU · 988d8aff · L46](https://github.com/UniXNU/UniXNU/blob/988d8affbe863b62a4101cef5164b8acfd1e555e/scripts/unixnu/profiles.py#L46) UniXNU | 已通过锁定的 Context 和 porting-record.validate 解析，example 保护有效 | 正式版 profile 和完整组件依赖 |
| 同芯片模板 | 仅借鉴方法 | [UniXNU-violin · a098e1f9 · L76](https://github.com/liang1228/UniXNU-violin/blob/a098e1f93b9424e20e7449a4d91c9d0248af3c5b/board.toml#L76) O81A | 仅借鉴分层。其 11.75 GiB 描述与 8 GiB 管理窗口都不复制 | O80 固件版本、内存、存储几何和卷标识 |
| 固件交接 | 改接口后复用 | [Mu-XringO1 · 4dccb881 · L14](https://github.com/ayyy7128/Mu-XringO1/blob/4dccb88119fe24788c847506da57f095996b7e79/Silicon/Xring/O1Pkg/Drivers/O1FdtDxe/O1FdtDxe.c#L14) O80 固件 | LiveFDT 复制到 BootServicesData，副本及原件均保留 | 最终地址、有效期和 EFI 图与同次 FDT |
| Linux 交接 | 仅借鉴方法 | [jinghu-linux · 592599bc · L302](https://github.com/ayyy7128/jinghu-linux/blob/592599bcb171bcc1840cb4dfe0aa0816c29fdad2/uefi/O1LinuxBoot/O1LinuxBoot.c#L302) O80 Linux | 区分继承的 LiveFDT 与下游 /chosen 更新 | 交接时点、initrd 和加载器占用 |
| 动态内存基线 | 仅借鉴方法 | [onepluspad-2pro-macos · c5dee36f · L207](https://github.com/yzddmr6/onepluspad-2pro-macos/blob/c5dee36fa8637bc6b558168fc0609f5ae8750547/boot/darwin/ErhaiMemoryFdt.c#L207) 一加 v0.15.0 | 借鉴 DDR 与许可交集、固定保留和双实现比对 | O1 无法假定相同 DDR 节点、引导器和地址 |
| 动态内存对照 | 仅借鉴方法 | [onepluspad-2pro-macos · 8ba1bacd · L135](https://github.com/yzddmr6/onepluspad-2pro-macos/blob/8ba1bacd308cd8c9f370867ffa0f331450a854c4/tools/erhai-memory.py#L135) 一加 v0.17.0 | 核心 Python AST 相同，新增 I²C 查找与测试 | 只对照，不切换至 26C91 |
| Bank0 和 Bank1 | 改接口后复用 | [Mu-XringO1 · 4dccb881 · L20](https://github.com/ayyy7128/Mu-XringO1/blob/4dccb88119fe24788c847506da57f095996b7e79/Platforms/Xiaomi/jinghuPkg/Library/MemoryMapLib/MemoryMapLib.c#L20) O80 12 GiB | 六段 Conv 与历史夹具一致。独立扣除 128 MiB DXE 堆 | 固件退出后每段所有权和仍运行的 DMA |
| 保留区 | 可以直接引用 | [Xiaomi_Kernel_OpenSource · 0b426219 · L147](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/soc/O1_reserved_memory.dtsi#L147) O1 | 固定 reg 实际取值与动态申请分开。10 个活跃申请合计 811 MiB | 最终叠加树、分配结果及固件保留清单 |
| Bank2 | 未知 | [Mu-XringO1 · 4dccb881 · L8](https://github.com/ayyy7128/Mu-XringO1/blob/4dccb88119fe24788c847506da57f095996b7e79/Platforms/Xiaomi/jinghuPkg/Library/MemoryMapLib/MemoryMapLib.c#L8) O80 12 GiB | 仅有注释，缺少 Conv 条目。整个 Bank2 隔离 | 独立所有权、别名、PA 位宽、IOMMU 和生命周期 |
| 窗口与窗外表 | 改接口后复用 | [DarwinBoot · e27fa7b0 · L296](https://github.com/UniXNU/DarwinBoot/blob/e27fa7b0708023282b7bc9850e2b913efe96b51c/DarwinBootPkg/Driver/MemoryWindow.h#L296) UEFI | 加载器可列上下两侧，保守模型只准无受限属性的普通内存 | 32 MiB 对齐下的内核偏移与完整引导头空间 |
| XNU 接管 | 需另写 | [UniXNU · 988d8aff · L398](https://github.com/UniXNU/UniXNU/blob/988d8affbe863b62a4101cef5164b8acfd1e555e/profiles/os/macos-27.3-26C5035r/patches/xnu-12377/window-outside-memory-adoption.patch#L398) 测试版补丁 | 额外接管只接受低于 gPhysBase 且在 DRAM 边界内的段。Bank2 不符合 | 26C62 配套补丁、pmap 页表及 DMA 安全 |
| 页元数据 | 仅借鉴方法 | [xnu · ac9718fb · L642](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm/pmap/pmap_data.c#L642) 公开 XNU | 页属性与反向映射表按覆盖跨度估算 | vm_page、附加页表和真实分配量 |
| CPU | 改接口后复用 | [Xiaomi_Kernel_OpenSource · 0b426219 · L19](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/soc/O1_cpu.dtsi#L19) O1 | 10 核 4 簇，静态顺序为 2+2+4+2，与 O1 公用 DTS 一致 | 各核 MPIDR、arm64e 特性和 PSCI |
| GICv3 | 改接口后复用 | [Xiaomi_Kernel_OpenSource · 0b426219 · L16](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/soc/O1_gic.dtsi#L16) O1 | GICD 与 GICR 基址对应 Mu，十份步长与区域长度匹配 | 在线核亲和性、ITS 状态及 IPI |
| 计时器 | 改接口后复用 | [Xiaomi_Kernel_OpenSource · 0b426219 · L11](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/soc/O1_timer.dtsi#L11) O1 | PPI 13/14/11/10 与固件 29/30/27/26 一致 | O80 CNTFRQ_EL0。7S Pro 的 38.4 MHz 未写入 |
| 早期日志 | 改接口后复用 | [Mu-XringO1 · 4dccb881 · L15](https://github.com/ayyy7128/Mu-XringO1/blob/4dccb88119fe24788c847506da57f095996b7e79/Silicon/Xring/O1Pkg/Library/O1RamLogLib/O1RamLogLib.c#L15) O1 DEBUG | 只读环形区重放。控制台处于已排除的 pstore 内 | 同一轮日志、头部与写入进度一致性 |
| UFS | 改接口后复用 | [UniXNU-xring-o1-common · 42939304 · L6](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringUfs/XringUfsBlock.cpp#L6) O81A | 离线只允许 READ(10) 分片，拒绝默认 LUN 和写方向 | 目标只读范围、容量、缓存和 IOMMU |
| UFS 队列 | 未知 | [Xiaomi_Kernel_OpenSource · 0b426219 · L40](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/soc/O1_ufs.dtsi#L40) O1 | DT 配置 MCQ，当前原型只支持已确认的 legacy 队列 | 接管时实际队列和 DMA 静止证据 |
| GOP | 改接口后复用 | [Mu-XringO1 · 4dccb881 · L164](https://github.com/ayyy7128/Mu-XringO1/blob/4dccb88119fe24788c847506da57f095996b7e79/Silicon/Xring/O1Pkg/Drivers/O1GopDxe/O1GopDxe.c#L164) O80 固件 | 退出启动服务时刷新定时器取消，完整显示保留区不回收 | 持续扫描、旋转、颜色和帧缓冲生命周期 |
| 面板 | 需另写 | [Xiaomi_Kernel_OpenSource · 0b426219 · L249](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_display_overlay.dtsi#L249) O80 | 三组面板需分批次，P3 的 60 Hz 模式也可能有 120 Hz TE | 面板 ID 与实际帧扫描证据 |
| 触控 SPI | 需另写 | [O1-WoA-Drivers · b3fec281 · L13](https://github.com/ayyy7128/O1-WoA-Drivers/blob/b3fec281e2fbdb24ae8d24b7b5734ba7933235fc/README.md#L13) O80 与 O81A | GT7997F 和 NT36536 分开，禁止复制控制器初始化 | 采样边界、SPI 版本及 IRQ |
| 触控 Linux | 仅借鉴方法 | [jinghu-linux · 592599bc · L28](https://github.com/ayyy7128/jinghu-linux/blob/592599bcb171bcc1840cb4dfe0aa0816c29fdad2/tools/jinghu-touchd/jinghu-touchd.c#L28) O80 Linux | 51×76 矩阵，按上层字段起点解释偏移 | 无接触与定位帧校准、接触 ID 稳定性 |
| 触控 WoA | 仅借鉴方法 | [O1-WoA-Drivers · b3fec281 · L580](https://github.com/ayyy7128/O1-WoA-Drivers/blob/b3fec281e2fbdb24ae8d24b7b5734ba7933235fc/drivers/touch/goodix_7997f_jinghu/o1touch.c#L580) O80 Windows | 完整帧按 TLV 单独解析，输出离线 HID 逻辑事件 | Darwin IOHID 接收、唤醒和误触 |
| 键盘盖 | 需另写 | [Xiaomi_Kernel_OpenSource · 0b426219 · L778](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_overlay.dtso#L778) O80 | 重放 RX68 子集，闭盖与断链释放。霍尔定义与 violin 不同 | 实物版本、lid/table 映射与供电 |
| Wi-Fi | 改接口后复用 | [UniXNU-xring-o1-common · 42939304 · L17](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringWifi/XringPcie.cpp#L17) O81A | 借鉴 PCIe 设备分层和 DMA 所有权约束 | O80 的共存、固件版本和电源仲裁 |
| 蓝牙 | 改接口后复用 | [Xiaomi_Kernel_OpenSource · 0b426219 · L44](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_bt_overlay.dtsi#L44) O80 | 静态 12 Mbaud 与不同实现的速率记录不一致 | UART 工作阶段及独立键鼠连接测试 |
| G925 内核 | 改接口后复用 | [UniXNU-xring-o1-common · 42939304 · L22](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringMaliCsf/XringMaliCsfABI.h#L22) O1 公用 | 普通 XringMaliCsf 接口头版本 2，选择器到 24 | macOS ABI 和图形内存一致性 |
| G925 用户层 | 需另写 | [NativeMaliMetal · a353fdb9 · L33](https://github.com/liang1228/NativeMaliMetal/blob/a353fdb9656be66bffd669381cb12099e7bcc1c0/runner-ios/include/xring_mali_transport.hpp#L33) iPadOS/O81A | 普通路径缺 25/26 号处理，23 号空列表条件有差异。另核 Perf 路径 | 修正两端契约、WindowServer 和真实合成 |
| 音频 | 需另写 | [Xiaomi_Kernel_OpenSource · 0b426219 · L18](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_audio_overlay.dtsi#L18) O80 | 含 CS35L43 和 CS35L45 定义，未绑定功放和总线 | 激活路由、编解码器、时钟与功耗 |
| 睡眠 | 未知 | [jinghu-linux · 592599bc · L22](https://github.com/ayyy7128/jinghu-linux/blob/592599bcb171bcc1840cb4dfe0aa0816c29fdad2/README.md#L22) O80 Linux | Linux 记录禁用深睡，熄屏与恢复分别验收 | 保存与恢复顺序及唤醒源 |
| 温控与充电 | 需另写 | [Xiaomi_Kernel_OpenSource · 0b426219 · L76](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_charger_mca_overlay.dtsi#L76) O80 | 仅记录协商结果，保留原厂保护 | 适配器、端口、温度、输入与电池端功率 |
| 系统与应用 | 未知 | [UniXNU · 988d8aff · L26](https://github.com/UniXNU/UniXNU/blob/988d8affbe863b62a4101cef5164b8acfd1e555e/profiles/os/macos-27.3-26C5035r/profile.toml#L26) 通用测试版 | 拒绝用测试版或 26C91 替代 26C62 | 正式输入、ABI、中文办公及各应用独立验收 |

## 补充核对的九项来源

| 模块 | 分类 | 依据及机型 | 结论 | 仍待核实 |
|---|---|---|---|---|
| 动态 Bank1 | 改接口后复用 | [Mu-XringO1 · d2056215 · L102](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Silicon/Xring/O1Pkg/Include/O1DynamicRam.h#L102) O1 | 按同一棵树和连续上限核对。不能把检测到的总容量当成许可 | 原树、缓存新鲜度及最终 EFI |
| 配置表副本 | 需另写 | [Mu-XringO1 · d2056215 · L42](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Silicon/Xring/O1Pkg/Drivers/O1FdtDxe/O1FdtDxe.c#L42) O80 社区 UEFI | 副本申请类型 4。标准设备树表核对要求类型 9 | 实际底树、安装时序与副本归属 |
| 只读启动介质 | 需另写 | [UniXNU · 71222d64 · L334](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/package/UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.c#L334) 通用消费者 | 依赖入口参数 HOB。缺失时返回成功也未必完成发布 | HOB 生产者、真实设备发布状态 |
| 固件底树 | 仅借鉴方法 | [Mu-Silicium · afbb34fc · L76](https://github.com/Project-Silicium/Mu-Silicium/blob/afbb34fc538b63ded6b767e644f800c55313e854/Silicon/Silicium/SiliciumPkg/Sec/Sec.c#L76) Mu-Silicium 对照 | 比对内存初始化、HOB 和平台库顺序 | 未确认与 O80 成品底树相同 |
| EFI 数据类型 | 可以直接引用 | [mu_basecore · e6a6ed8c · L11](https://github.com/microsoft/mu_basecore/blob/e6a6ed8c952a8562f220365c5a45259b2b105657/MdePkg/Include/Guid/Fdt.h#L11) Mu_Basecore 对照 | 用主机与 ARM64 头文件断言核对结构和表标识 | 固件绑定版本和运行时内存种类 |
| 正式版选择器 | 仅借鉴方法 | [UniXNU · bc328341 · L26](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/profile.toml#L26) 26C62 社区候选 | 分开核对系统构建号和内核部署平台 | 匹配的工具链、ABI 和授权材料 |
| 内核引导参数 | 可以直接引用 | [xnu · ac9718fb · L63](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/pexpert/pexpert/arm64/boot.h#L63) XNU 公开基线 | 核对交接字段及头部宽度 | 实际 26C62 内核和同次运行记录 |
| DMA 子页 | 仅借鉴方法 | [ArmSmmu4K · 1ed0093b · L19](https://github.com/UniXNU/ArmSmmu4K/blob/1ed0093b003d6f90cbd2f93f01f2c27cb4afeaec/ArmSmmu4KLive.h#L19) ArmSmmu4K 对照 | 4 KiB 设备子页和 16 KiB 系统页分开核对 | 实际设备流与页表世代 |
| G925 另一实现 | 改接口后复用 | [UniXNU-xring-o1-common · 42939304 · L6673](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringPerf/XringMaliCsfPerf120V26b.cpp#L6673) Xring O1 共用库 | Perf v2.6b 有 25 和 26 号处理分支 | 实际选择、用户层和设备端 ABI |

## 12 月 29 日增量证据

首表保留 12 月 27 日的锁。新分支与额外选读路径见 [逐项来源](refresh-20261229/index.md)。新版 Mu 在运行时调整 Bank1，Bank2 仍无准许区。主线登记的第三方 O80 工程仍指向测试版。

[动态交接](../docs/dynamic.md) · [动态池占用](memory/dynamic/pools/summary.md) · [26C62 独立解析](../docs/release-dry.md)

[温控和充电](power/evidence.md) · [PD 与 PPS 五档](power/compatibility.md) · [音频拓扑](audio/topology.json) · [休眠与唤醒](sleep/summary.md)

[固件入口](../docs/entry-source.md) · [双入口及类型差异](../docs/table-route.md) · [最新分支核对](tip-20261229/summary.md) · [G925 两条路线](../docs/mali-bridge.md)

[内存与表容量](memory/budget/sources.md) · [三套板级编译](arm-board/build.md) · [UEFI 对照编译](uefi-units/summary.md) · [XNU 局部编译](xnu-units/summary.md)

## 第二次交接核对

[O80 固件菜单](https://github.com/ayyy7128/Mu-XringO1/commit/286b21be2f79b110718b13fa9cd2d434d8576a6b)为 jinghu 添加可选的 UniXNU 和 DarwinBoot。随后一个提交更新启动槽信息的来源。主机复核 [应用与加载器接口](bringup/route.json)，未确认零售固件已有该路径。配套 KernelSU 功能用于 Android 内同步，尚无证据说明菜单需要 Root。

[扩展内核](bringup/kernel.json)链接 37 个本板模块。[Windows 驱动的供电方向检查](bringup/direction.json)只对照反向供电判断，不使用别的机型的充电参数。详见[独立复核](../docs/bringup.md)。

## 16 GB 与系统负载

[双规格核对](../docs/efficiency.md)根据同一次的三段内存、保留区、固件上限和 EFI 表计算候选页。容量标签不赋予内存所有权。原 12 GB 引导入口保持原有上限。

[O1 处理器声明](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/soc/O1_cpu.dtsi)中的四组 CPU、空闲时序与频点已在主机核对。控制器、温控、唤醒及功耗未在实机验证。

## 配置保护

主线 gitlink 与 components.toml 对 ArmCpu、ArmDTPlatform、GopFramebuffer、DarwinBoot 的提交记录均不同。使用父树 gitlink，保留冲突见 [schema.json](schema.json)。O1 SoC 层来自 violin 的 feeds，内部引用的小米上游为另一分支，不能覆盖 dijun-v-oss 的 O80 资料。

[机器可读草案](../boards/jinghu/board.draft.json) 含仓库、完整 SHA、文件、符号、行号、证据级别及待核实条件。地址信息仅用于脱机静态交叉检查，未填入可启动配置。

实机功能另见[验收记录](acceptance/acceptance.md)。主机测试不提升实机等级。
