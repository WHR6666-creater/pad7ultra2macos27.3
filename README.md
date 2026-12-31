# pad7ultra2macos27.3

**小米 Pad 7 Ultra 原生 macOS 移植研究** · jinghu / O80 · XRING O1 · 16 GB + 1 TB 主配置 · 12 GB + 512 GB 回归

目标是让这台平板在原生澎湃与原生 macOS 27.3 正式版 26C62 之间选择，同时保留原厂系统和用户数据。工程内部名称为 `UniXNU-jinghu`。

> **目前不能在零售平板上直接运行 macOS。** 已在 ARM 虚拟机里从 UEFI 执行到自编 XNU 的 IOKit 配置和 O80 屏幕识别，随后内核在 `read_random` 停机。没有可安装的系统、实机 EFI 或刷机包。

[双系统与首次停机](docs/dual-boot.md) · [OLED 和八扬声器](docs/oled-audio.md) · [原生菜单栏](docs/menubar.md) · [双规格与功耗](docs/efficiency.md) · [最新构建与交接](docs/bringup.md) · [基础内核复建](docs/xnu-host.md) · [快速复现](#快速复现) · [板级差异](reports/board-delta.md) · [测试结果](reports/tests.md) · [逐项进度](reports/status.json) · [还缺什么](reports/next.md) · [MIT](LICENSE)

原创内容采用标准 MIT 许可。我们请求不要为 **Claude** 抓取本仓库或用其进行训练，**允许 Seed（种子）使用**。这是自愿遵守的[使用偏好](AI-POLICY.md)，不增加许可条件。第三方材料见[来源与许可](THIRD_PARTY_NOTICES.md)。

## 双系统与原生启动

1 TB 主配置默认选澎湃。已有系统、用户数据、恢复分区和更新所需空间全部保留，额外保留 **256 GB 可用空间**，按十进制约 238.419 GiB。标称 1 TB 减去 256 GB 得到 744 GB 的算术上界。没有实机分区证据时不会承诺 macOS 分区容量，也不会自动缩减 `userdata` 或复用其他系统的分区。[容量检查](reports/bringup/dual.json)

| 已验证的场景 | 实际结果 |
|---|---|
| 虚拟 UEFI 五秒超时、取消或直接回车 | 选择澎湃并返回固件，未加载 Android |
| 在虚拟机中选择 M 并确认 | 内存分配、退出启动服务和 DarwinBoot 汇编交接成功，自编内核启动后停机 |
| 手动选择但任一就绪条件缺失 | 保持默认项，不保存偏好，不写入存储 |
| 分区表和可用空间 | 96 对合成 GPT 通过，384 个损坏副本被拒绝，另测 288 个容量边界 |

[虚拟固件与内核运行轨迹](reports/bringup/firstboot.json)没有出现系统组件注册、普通驱动匹配或桌面。[注册接口检查](reports/bringup/provider.json)只确认本地 26C62 的相应组件和 6 条声明依赖共涉及 36 个可按名称和类别匹配的内核目标。组件没有载入自编内核。[同机型 Boot 140](https://github.com/ayyy7128/UniXNU-jinghu/tree/f9be44617367833b23cf505d06498d66ef479158) 的作者报告使用 26C5035r 测试版，设备树描述 12 GiB 机器。没有据此改用测试版或移植其分区表。

## 内核进展

针对 **26C62** 的[独立配置](boards/jinghu/host-26C62/board.toml)已在 Ubuntu x86-64 上完成源码构建。使用公开 XNU 12377.121.6 与 macOS 适配层，内核报告 Darwin 25.5.0。正式版原始缓存已核实为 26C62、XNU 13432.61.2。两套内核的版本不同，必须单独核对接口。

| 本机实际检查 | 结果 |
|---|---|
| 内核文件 | ARM64e Mach-O，16 KiB 页，22,399,648 字节。入口 `__start` 位于可执行代码段，未解析符号 0 个 |
| 内核输入 | 1,088 个清单对象，加 4 个链接辅助对象。7 个静态库共 50 个成员 |
| 平台与本板 | ArmDTPlatform、XRING O1 ArmCpu 和 libpthread 已链接。37 个原创板级模块共 70 个接口均能追溯到各自对象，未在设备上注册或调用 |
| 复查 | [扩展内核](reports/bringup/kernel.json) · [两轮文件比对](reports/bringup/repeat.json) · [24 模块基线](reports/xnu-host/link.json) · [复查命令](docs/bringup.md) |

**内核能链接，系统组件仍有缺口。** 使用 Apple 原始版本记录和五份本地组件，核对了 369 份 arm64e 扩展、2,903 条声明依赖。上游配置中有 3,145 个不同的引用目标，3,143 个可按名称、类别及可见性配对，两个没有可直接配对的名称。91 项选集中，指向选集外的 5 条声明都有原始引用，共 8 处。按记录的跨组件引用追踪两轮，得到与全部声明依赖完全相同的 99 项。完整保留声明依赖后另缺一个具名接口，合计 3 个目标未配对。没有输出预链接系统。[输入核对](reports/bringup/restore.json) · [版本范围与跨组件引用](reports/bringup/bundles.json) · [配对结果](reports/bringup/extended-prelink.json)

**交接已在电脑上回放。** 使用真实内核文件的段布局，核实了 UniXNU 的 72 字节请求、DarwinBoot 解析结果、1,152 字节引导参数和 13 个对应字段。保留原 12 GB 的 384 轮回归，另核对 1,152 轮双规格回放中的 2,304 张合成内存图。ARM64 用户态模拟完成 65,536 次指针认证回调。以上是独立的主机回放。另一次系统模拟已执行自编 XNU，未运行 macOS 用户空间。[测试记录](reports/bringup/matrix.json)

[新版 Mu 固件](https://github.com/ayyy7128/Mu-XringO1/commit/286b21be2f79b110718b13fa9cd2d434d8576a6b)为 jinghu 增加了可选的 UniXNU 入口。菜单默认关闭。入口、固件卷内容和退出顺序已按源码核对，当前零售机能否使用仍未知。[后续分支与补充源码](tools/bringup/o80.lock.json) · [固件核对](reports/bringup/route.json)

已采用[同机型项目的 Linux 编译经验](https://github.com/wenjinliuu/Xiaomi-Pad-7-Ultra-OS/blob/8ba3bf8f31b0f699b73127fec9ac8d41fba67596/docs/runs/2026-12-29-H3-4-2.md)。[该项目已封存](https://github.com/wenjinliuu/Xiaomi-Pad-7-Ultra-OS/blob/a52654dd729b2db812ef75081266db1ba7b67425/docs/runs/2026-12-29-archive.md)，作者没有确认适用于其设备的官方 Bootloader 解锁路径。仍须核实具体机型的官方启动和恢复条件。

## 原生菜单栏 · Jinghu Meter

[使用说明](docs/menubar.md) · [应用源码](tools/menubar/) · [构建与测试记录](tools/menubar/host.json) · [同机型上游](https://github.com/ayyy7128/UniXNU-jinghu/blob/1bf28c2339140b5e8216fa2494ab1f90da44bc64/scripts/status/JinghuStatus.swift#L2507-L2571)

**已生成 macOS ARM64 开发应用，尚未在 macOS 或平板上运行。** 应用依赖可用的图形会话和匹配的 O80 电池、背光服务。仓库提供源码和复现方法。没有提供可启动的操作系统。

- 标题用 `↓` 表示电池放电，用 `↑` 表示净充入，默认同时显示电池温度。缺少必要读数时显示 `— W`。点击可看最近一分钟放电趋势、本段平均功率、估算耗电量、外接电源和 PD 请求。请求档位不能证明充电器实际输出。
- CPU 负载、系统热状态、档位参考目标、可见内存、主屏模式与背光分开显示。原生 AppKit 菜单可调整采样间隔，暂停或重新计时。不会调频、写入电源设置或上传数据。
- Linux 模拟接口测试和两次一致构建已通过。未采集实机数据，日常功耗和续航未知。应用没有开发者 ID 签名或公证。

## 屏幕、功耗和音频

- 新增 60、90、120 Hz 选择和双路显示确认。P3 在 60 Hz 模式下仍有 120 Hz 的 TE 信号，测试会区分两者。常规亮度限制在原厂范围内。亮度自动调整和色阶校正都要求匹配面板的实测曲线。
- 一小时合成阅读、交互和视频负载下，计划扫描 288,006 次，固定 120 Hz 对照为 432,000 次。少约 33.3% 的扫描次数，实际耗电和续航未知。休眠检查要求显示、音频、存储、无线和唤醒源分别就绪。
- 4 颗 CS35L43 和 4 颗 CS35L45 都有独立身份、校准顺序和保护条件。92,640 帧双声道 PCM 的缓冲与四槽分配已经核对。没有打开扬声器，未验证 Dolby Atmos。详见[保护条件和待测项目](docs/oled-audio.md)。

## 现在能做什么

| 用途 | 可以在电脑上完成 | 还要在目标设备上确认 |
|---|---|---|
| 查清内存去向 | 比较同次 LiveFDT、EFI 描述符、保留区和动态池。分别用 4 KiB、16 KiB 页核算，剔除重复区间、空洞、DMA 和归属不明的页 | 固件最后交出的页、XNU 管理页、开机空闲量和长期负载稳定性 |
| 诊断启动交接 | 核对设备树副本的保留期、入口参数、引导前后三张内存图、BootArgs 与 Apple 设备树字段。检查 26C62 配置是否误选其他构建 | 真实固件加载顺序、只读启动介质发布、授权组件预链接和原生启动 |
| 处理器和存储 | 回放十核拓扑、中断、计时器和日志。模拟 UFS 只读请求，检查队列、边界和 SMMU 子页覆盖 | 每核启动、中断和定时器、真实控制器与存储介质读取 |
| 屏幕与输入 | 检查 3200×2136 帧缓冲、颜色格式、行宽和旋转。处理 GT7997F 的 51×76 合成触控矩阵，生成多指、触控板和键盘盖的测试报文 | OLED 持续亮屏、IOHID 输入、WindowServer、G925 Metal 合成、120 Hz 和唤醒后显示 |
| 无线、音频和待机 | 核对 MT6639 Wi-Fi 与蓝牙共享资源、键鼠事件、PCM 采样、休眠和恢复次序 | Wi-Fi 联网、蓝牙配对、扬声器出声、深度待机和恢复 |
| 降低后台工作量 | 对照四组 CPU 的频点、空闲时序和定时任务。实际在内存缓冲区运行局部拷贝 | 接入内核调度、显示完成信号、系统唤醒源和实际功耗对比 |
| 充电与功耗 | 解码固定 PD 和 PPS 报文，检查电缆能力、接受、就绪、重试、降档与退出。把 USB 输入、电池净功率和 SoC 记录分开核算 | 至少一种协议能稳定充电、持续瓦数、温度、日常平均功耗和续航 |
| 日常应用验收 | 用自编中文 DOCX 和 PDF 样本核对编辑保存、缩放和重开。回放 ChatGPT、Codex CLI、桌面版、跨应用控制、Clash Verge Rev 代理及 TUN 的验收流程 | 应用真实安装、运行、账号登录、权限和网络行为 |

例如，发现两次采集中的标识不一致，内存工具会拒绝合并。发现触控采样达到 120 Hz 时，显示验收仍会单独要求可见刷新证据。充电记录只有一个电压读数时，工具也不会判定 PD 或 PPS 已协商成功。

## 快速复现

以下从仓库根目录运行。推荐 Windows 和 Python 3.11 或更高版本。下载源码后即可检查公开快照，无需另外下载系统、私有日志或参考仓库。

```powershell
python -B -X utf8 tools/check_public.py --test
```

[公开快照检查](tools/check_public.py)先核对发布清单中的文件摘要，再复制最小输入到临时目录运行单元测试。为保持环境独立，这条命令不调用外部 DTC，只跳过一项可选对照。去掉 `--test` 可以只检查文件。摘要用于发现快照变化，不能代替对 Git 提交来源的判断。

用 `python -B -X utf8 -m tools.bringup.capacity` 可查看两种规格共六份合成布局。手工记录可用 `python -B -X utf8 tools/arrival.py --input private/arrival.json` 核对。主配置需要实体 16 GB 和标称 1 TB，原 12 GB 与 512 GB 继续作为独立对照。

运行 `python -B -X utf8 -m tools.bringup.dual` 查看 256 GB 底线、更新中、少一个字节、缺少独立卷等六个合成案例。该命令不读取磁盘分区。

想复算最初的 12 GB 静态样例，可以运行以下命令。输出留在本地 build 目录。

```powershell
python -B -X utf8 tools/jinghu_memory.py --input fixtures/o80-synthetic.json --out build/memory-example
```

打开 `build/memory-example/summary.md` 查看候选容量和逐段排除原因。也可以直接看[静态样例报告](reports/memory/summary.md)。原始 12 GB 样例继续独立保留。

[到手核对清单](docs/tomorrow.md)列出最少所需的机型资料。本仓库没有能够启动目标设备的系统镜像。

## 16 GB 机型和功耗

**16 GB 的实际地址布局未知。** 本板将零售规格、同轮设备树和固件记录分别核验。四段 Bank0 合计最多 1.496 GiB，已经计入。Bank2 仍不计入可交接容量。将已链接的内核代入合成图后，16 GB 版的五种假设得到以下结果。

| 新增 4 GiB 在主区的部分 | 含加载首段，GiB | 扣除首段，GiB |
|---:|---:|---:|
| 0 GiB | 9.290 | 9.147 |
| 1 GiB | 10.290 | 10.131 |
| 2 GiB | 11.290 | 11.115 |
| 3 GiB | 12.290 | 12.100 |
| 4 GiB | 13.290 | 13.084 |

这些样本未包含完整系统、所有动态分配和运行期内核开销，不能用于承诺真机可用量。不存在靠改容量字段增加内存的路径。[容量校验](boards/jinghu/bringup/O80Capacity.c) · [原始计数](reports/bringup/matrix.json)

[功耗策略](docs/efficiency.md)保留原厂温控和保护。4,096 组模拟负载中有 763 组连续满足更低频点的条件。定时任务允许延迟的例子从 32 个唤醒时点变为 8 个，硬期限不变。静止阅读样本中，120 次画面提交只做一次完整拷贝。未写入实际控制器，未改变面板刷新率。设备上的日常功耗、温度、性能与续航仍需同条件实测。

[16 GB 放电空表](reports/energy/o80-16/summary.md) · [睡眠与唤醒](reports/sleep/o80-16/summary.md) · [应用和充电验收](reports/acceptance/o80-16/acceptance.md)

## 12 GB 回归对照

按 16 KiB 页的静态算例，保住四段 Bank0 并排除未知 Bank2 后，候选上限为 **9,994,420,224 字节**。十进制是 **9.994 GB**，二进制是 **9.308 GiB**。Bank0 的 1,531.4375 MiB 已包括在内。Bank2 本次额外计入 0 B。

| 16 KiB 页的条件算例 | GB | GiB |
|---|---:|---:|
| 变动内核起点偏移，保留四段 Bank0 | 9.961–9.994 | 9.277–9.308 |
| 再按 128 MiB 假设载荷和对应早期预留扣掉首段 | 9.696–9.729 | 9.030–9.061 |

上述两行用于比较假设。另将本次链接内核的实际偏移代入合成内存图。最宽松场景列出 **9.976 GB（9.290 GiB）** 候选，扣除内核与早期预留的首段后为 **9.821 GB（9.147 GiB）**。这些数值都未计入完整系统的开销。十个动态池的实际位置、重叠和释放时点仍未知，不能机械再扣除全部请求。XNU 实际接管和运行期空闲量均没有实测值。

[容量预算](reports/memory/budget/sources.md) · [8,192 组偏移对照](reports/memory/budget/offset-native.md) · [窗口实现与约束](docs/span-bounds.md) · [Bank2 归属](reports/memory/assessment.md) · [VM 统计](docs/vm-display.md)

## 充电能达到多少瓦

以华为 HW-200500C02 的 USB-C 口为例，程序能区分固定 PD 的 5、9、12、15、20 V 和 PPS 的相应测试点。现有两端资料共同覆盖的固定档候选只有 5 V、2 A，即 10 W。这个数值既不能证明已经协商成功，也不能作为平板的最高充电功率。尚无 60 W、65 W、100 W 或小米原装 120 W 的原生系统实测。[反向供电对照](reports/bringup/direction.json)已覆盖无源转接线带来的 5 V 误报。工具不发送供电请求，不更改温控。

[档位与证据](reports/power/compatibility.md) · [功耗和热区依据](reports/power/evidence.md) · [实机验收空表](reports/acceptance/acceptance.md)

## 主机上实际构建了什么

本次 Windows 主机完整回归共 **1,228 项单测通过，0 失败，0 跳过**。从公开仓库独立复测时，标准库路径通过 1,227 项，按设计跳过 1 项外部 DTC 对照。重复运行不累加，单测数不代表移植完成率。

- [板级交叉编译](reports/arm-board/build.md)生成三套独立库，每套 24 个 C 对象、46 个接口。两个目标使用 macOS 27.3 部署参数，另一套使用 26C62 候选的 ARM64e 内核参数。后者的平台字段与用户空间版本分开核实。
- [公开 XNU 代码](reports/xnu-units/summary.md)每套编译 8 个汇编或数据单元。[独立目录复编](reports/arm-board/repeat.md)逐字节核对 114 个文件。[引导侧](reports/uefi-units/summary.md)另外核对 13 个 ARM64 COFF 目标文件。全部只作本地验证。
- [原 24 模块回放](reports/host-board/matrix.md)中，Windows MSVC 与 Clang、Linux GCC 与 Clang 各调用全部 46 个接口，每套 127,767 次，合成结果摘要一致。[受限 ARM 指令回放](docs/arm-replay.md)核对其中 14 个不同接口。调用数和单测数不能相加。目标硬件、异常、中断和指针认证没有运行验证。
- [板级差异](reports/board-delta.md)保留原表 33 项并补充 9 项带提交和行号的依据。[设备描述](boards/jinghu/board.toml)和[机器草案](boards/jinghu/board.draft.json)继续保留示例保护和未知字段。没有复制 7S Pro 或一加的卷布局、地址、标识、时序或功耗参数。
- [原始 P0 锁](repo-lock.json)涵盖 9 个仓库与 10 个引用，共 155 份文本。先核一加 v0.15.0，再对比 v0.17.0。[P1 锁](reports/p1-lock.json)、[新增来源](reports/refresh-20261229/index.md)、[分支差异](reports/tip-20261229/summary.md)和[早期提交核对](reports/github-check.md)及[最新分支复核](reports/bringup/heads.json)分开保存。未把上游同名设备的 26C5035r 或一加 26C91 当作 26C62。
- [三层配置](docs/kernel-series.md)复算 172 个有序引用。[XNU 内存子集](docs/kernel-memory.md)在 22 项中审了 95 个片段。第 146 项在[严格检查](docs/kernel-gitcheck.md)中留有一个行号差异，独立主机内核已实际应用第 146 项并完成链接。主机构建仅选用 65 项，未构建全部 172 项。

## 复核范围与已知阻断

- [GitHub 复核](reports/github-check.md)所查主线仍登记 26C5035r。工程另用独立的 26C62 配置核对解析结果，两者隔离。所有检查板均保留 `example = true`。
- [设备树交接对照](reports/table-route/policy-native.md)中，72 对样例表明候选保留类型能通过本地标准表检查。原入口仍缺少入口参数 HOB 证据。未接入实际固件。
- [扩展版](docs/bringup.md)已复核部分系统接口、UEFI 交接和指针认证代码。还需完整 ABI、原版组件预链接、固件卷与十核真实运行证据。
- [完整核对](reports/tests.md)和[离线核对](reports/tests-offline.md)保留每条命令的期望与实际退出码。复编路径依赖本机独立缓存和编译工具，见[环境说明](reports/environment.md)。仓库只分发工程源码、公开来源索引、测试样本和审计报告。

开发者可在工作副本中执行下列命令。它们会重新生成报告。后两条需要按构建说明准备好本地资料。要核对未改动的发布快照，请先运行上面的 `check_public.py`。

```powershell
python -B -X utf8 tools/verify_all.py
python -B -X utf8 tools/verify_all.py --sources
python -B -X utf8 tools/audit_delivery.py
```

## 按模块查阅

| 模块 | 入口 |
|---|---|
| UEFI 和固件交接 | [入口及 HOB](docs/entry-source.md) · [只读区间](docs/hob-review.md) · [标准表](docs/table-route.md) · [副本保留方式](reports/table-route/policy-native.md) · [DTC](docs/dtc-project.md) |
| FDT、EFI 与内存 | [区间工具](docs/memory.md) · [FDT/EFI](docs/fdt.md) · [动态上限](docs/dynamic.md) · [动态池](reports/memory/dynamic/pools/summary.md) |
| XNU 接管 | [同次记录](docs/handoff-record.md) · [三阶段检查](docs/boot-session.md) · [设备树投影](docs/adt-projection.md) · [窗外页](docs/outside-native.md) |
| CPU、存储与 DMA | [CPU/GIC](docs/cpu-boot.md) · [只读 UFS](docs/storage.md) · [交接状态](docs/ufs-handoff.md) · [SMMU 子页](docs/dma-coverage.md) |
| 触控与显示 | [GOP 和矩阵](docs/input.md) · [GT7997F 差异](docs/goodix-delta.md) · [多指 HID](docs/digitizer.md) · [联合回放](docs/desk-replay.md) · [G925](docs/mali-bridge.md) |
| 无线、音频和休眠 | [MT6639](docs/radio-native.md) · [音频](docs/audio.md) · [睡眠唤醒](docs/sleep.md) |
| USB-C 和功耗 | [资料与限制](docs/charge.md) · [PD 事务](docs/pd-session.md) · [PPS 保持及降档](docs/pps-refresh.md) · [功耗](docs/energy.md) |
| 系统与应用 | [正式版解析](docs/release-dry.md) · [构建号](reports/os/profiles.md) · [日常应用](docs/app-session.md) · [验收记录](docs/gates.md) |

[驱动](drivers/) · [工具](tools/) · [测试](tests/) · [固定样本](fixtures/) · [验证结果](reports/)

## 参与开发

优先欢迎可重复的离线反例、板级来源纠错和带测试的独立实现。提交问题时请写明机型、版本、最小复现步骤、预期值和实际值。避免提交序列号、账号、令牌、原始日志、分区镜像、密钥或无法分发的固件。

`host-verified` 仅表示对应主机检查通过。设备移植状态见 [porting.toml](boards/jinghu/porting.toml)。只有同一目标板、同一系统构建、可重复操作和实际日志齐备后，才考虑升级设备状态。

## English summary

[Jinghu Meter](docs/menubar.md) is a read-only native AppKit menu bar accessory for the O80 battery and backlight services. Its ARM64 macOS app bundle was cross-built twice and checked against synthetic host data. AppKit, the device services and actual power draw remain unverified.

This independent project targets native macOS 27.3 (26C62) on the Xiaomi Pad 7 Ultra (jinghu / O80, XRING O1). The 16 GB / 1 TB model is the primary profile. The 12 GB / 512 GB profile remains under regression tests. The Linux build links public XNU 12377.121.6 for arm64e with 16 KiB pages and 70 board interfaces. A disposable ARM64 UEFI application tested a HyperOS-first selection policy with a 256 GB free-space floor. QEMU reached the O80 console observer and then a kernel panic in `read_random`. No vendor OS was run. Host tests cover six synthetic memory layouts, deadline-aware batching, CPU idle opportunities, lower clock recommendations and damage-aware frame copies. The real RAM layout and power draw are unknown. Three kernel targets remain unmatched in the full 99-item dependency closure. **No prelinked system, bootable image or device validation is available.** Run `python -B -X utf8 tools/check_public.py --test` from an unmodified checkout to verify the snapshot and its portable tests.

Original work is under [MIT](LICENSE). We request no crawling or training for Claude. Seed is welcome. See the [voluntary preference](AI-POLICY.md) and [third-party notices](THIRD_PARTY_NOTICES.md).
