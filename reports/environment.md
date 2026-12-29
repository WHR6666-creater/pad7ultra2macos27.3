# 主机、源码和许可证记录

## 12 月 27 日初查

2026-12-27 在 Windows 的 PowerShell 环境初查。UniXNU-jinghu 使用独立的 Git 工作树。没有运行设备工具和第三方安装流程。

| 项目 | 状态 | 依据 |
|---|---|---|
| Git | 可用 | 2.55.0.windows.2 |
| Python | 可用 | 3.13.5，标准库含 tomllib |
| MSVC | 可用 | VS 2022 Community 14.41.34120，Windows SDK 10.0.22621.0。主机 x64 编译，UFS 另核 x86 目标文件 |
| clang-tidy | 可用 | 17.0.3，ARM64 与 arm64e Apple Darwin freestanding 静态检查，临时基本类型头无 SDK |
| WSL | 无可用发行版 | 初次受限环境见 Wsl/E_ACCESSDENIED。后续只读列表成功，输出为空。未启用或安装 |
| dtc | 未发现 | PATH 无独立命令。单独编译 dgibson/dtc 的 libfdt 只读子集交叉核对 |
| clang、clang-cl、gcc、cmake、make、rustc、ld.lld | PATH 未发现 | 未推断所有磁盘绝对没有安装。ninja 可见 |
| Mac、Xcode 与 Apple SDK | 未接入 | 缺匹配的构建环境。系统镜像、运行时、驱动实际 ABI 与设备均未提供 |

[UniXNU 主机构建要求](https://unixnu.com/guide/requirements) 描述 macOS 与 Linux 两条主机路径。macOS 用 Xcode 和相应 SDK，Linux 需要带 XNU 专用改动的 Clang、Mach-O 链接工具与生成器。Windows 上的 C 单元编译无法替代它们。[macOS 专项指南](https://unixnu.com/porting/macos) 的示例为 arm64e 26C5035r。完整 macOS 构建还需匹配 macOS SDK、受权的系统输入、内核缓存、信任缓存、数据种子及各项 ABI 材料。文档中的镜像、提权及发布操作未执行。

## 12 月 29 日的主机补充

本轮使用工程内的便携编译器。使用 [Zig 官方版本清单](https://ziglang.org/download/index.json)和[签名信息](https://ziglang.org/download/)核对 0.17.1 的 Windows x86_64 压缩包，共 100,343,666 字节。归档 SHA-256 为 `b03f477a1943673e02aca0f570e8030dffd536ce1f45cbc4d3326ec31159562e`。使用已有 PyNaCl 验证签名和可信注释。仅在工程的 `build/zig-official/` 下选取编译器、内置 C 头和许可等文件，未安装、未改系统 PATH。核验和解包见[本地程序](../tools/zig_portable.py)。由它提供的 Clang 版本为 22.1.8。

- [DTC 工程](../docs/dtc-project.md)使用固定的 Linux v4.14 文本、同版词法与语法生成文件和自写兼容层。主机 DTC 由 11 个原始源单元及兼容层编译得到，未下载 DTC 二进制。只对合成样本进行比较。每次提供给单元测试子进程前重新核对来源和程序摘要。
- [引导侧来源](uefi-units/sources.json)包含 Mu-Silicium 比较树、其固定的 microsoft/mu_basecore、Mu-XringO1 和 UniXNU 选读文本。底树按 LICENSE 或 BSD-2-Clause-Patent 及文件声明核对。使用其中 34 个头文件作比较，未声称这些树就是实机固件。入口、内存表及引导说明按文本分析，不调用上游引导脚本。初查所述底树版本不明的限制仍在。
- [第一批增量](refresh-20261229/index.md)共 13 份选择记录、104 个文本条目。[进一步核对](tip-20261229/summary.md)保留 5 组新的比较文本和 14 个选读条目。[主机复核锁](rehearsal/)覆盖 11 个仓库和 125 个文本条目。各阶段存在相同文件，不能相加当作独立文件数。另保留[本机 Git 对应实现](rehearsal/git-for-windows--git.json)和 [DTC 的源码锁](dtc-project/sources.json)。Git 文件按 COPYING 仅供静态查读，不编译。测试只用主机既有 Git 在临时样本中进行应用前检查。
- 选定 XNU 基线为 xnu-12377.121.6。除公开源码单元编译外，额外选读的内存区间和设备树字段遍历函数只用于独立测试程序。此项 Windows 检查不链接内核。对自写的部分板级函数还执行了[受限的 ARM 整数解释](../docs/arm-replay.md)。缺少 XNU 专用编译器功能、匹配 SDK、授权组件和实机证据。详细范围见[构建说明](../docs/host-build.md)。
- 页面宽度检查在预先已有的浏览器中用独立临时配置完成，只打开本工程内置的空白示例。没有操作账号、真实系统设置或平板。独立于总测试，无浏览器时仍可复算标准库测试。

## 12 月 29 日的专用 Linux 构建

经单独授权在工程内注册一套 WSL 2 Ubuntu 24.04.5。初查时没有可用发行版，它成为默认发行版。没有替换 Windows 工具、安装 Apple 系统、连接设备或改动引导设置。

- [Ubuntu 官方发行目录](https://releases.ubuntu.com/noble/)提供 AMD64 版 WSL 输入，SHA-256 为 `bb415d824822c4b878125729af451a5d18fb13d1cf5cbed9a7393ad64ac6039e`，导入前已核对签名及文件摘要。
- 仅在专用发行版内准备依赖。Ubuntu GCC 13.3、系统 Clang 18、自建 Clang 24.0.0git、ld64 956.6、Python 3.12.3。非特权账户、只读源码挂载、隔离网络和设备。未发布虚拟磁盘、工具链或编译产物。
- [Linux 构建及版本边界](../docs/xnu-host.md)独立于此前 Windows 的源码片段与对象核对。保存[本机链接记录](xnu-host/link.json)和[重复编译结果](xnu-host/repeat.json)。设备启动与硬件可用性仍无实测。

## 选读、锁定和复算

- 先运行 `python tools/catalog.py`。验证 170 条、9 个 P0、16 个 P1、41 个 P2、5 个 Lead 和 99 个 Index。只读 P0 的 HEAD、分支或标签，剥离附注标签到 commit。9 个仓库按一加双标签分为 10 条锁，已核对 155 份 P0 文本。分支与标签若变化，旧提交路径保留，历史锁和差异在 reports/lock-history 本地保存。
- `tools/upstream.py --first-pass` 对应首轮 HTTPS 元数据及所需的父项目文本。`tools/selected.py` 先解析父树和 feeds。`tools/references.py --select` 增补板级文件，`tools/verify_micode.py` 按实际目录树核对 MiCode。`tools/phase2_refs.py` 在 P0 之后定向核对三项 P1。`tools/verify_sources.py --fetch-trees --update-lock` 通过单提交树核实 P1 并写入校验信息。上述为本次获取链路，刷新会写新的本地锁，不属于离线测试。
- 锁定复算直接运行 `python tools/verify_sources.py`。如单个项目的参考副本缺失，`python tools/restore.py UniXNU/DarwinBoot --online` 仅按已锁 SHA 恢复该仓库选定文件。去掉 --online 仅校验本地文件。不会覆盖已改副本。
- 使用匿名 HTTPS、短连接超时、禁用交互和凭据助手。除 MiCode 先用 tree:0 后按路径取树外，按单提交 blob:none 读取树和 gitlink。选定源码文件单独取回，逐个比对 Git 对象及 SHA-256。不递归拉取子模块、系统发布物或设备二进制。P1 仅含公共 XNU、NativeMaliMetal 和 libfdt，共 17 份文本。Lead、Index、P2 均未抓取。
- 主线真实 gitlink 决定 DarwinBoot 等版本。components.toml 列出的若干 revision 不同，已在 [schema.json](schema.json) 保留双方提交。7S Pro 的 feeds 固定 O1 common 与 NativeMaliMetal。对照 SHA 和实际远程解析值分开保存。Mu-XringO1 的 Mu-Silicium 完整底树未在此轮构建，未把独立底树 HEAD 视作匹配版本。

## 许可和复用范围

| 来源 | 选读许可信息 | 实际用途 |
|---|---|---|
| 一加、UniXNU、DarwinBoot、violin、O1 common、Mu、NativeMaliMetal | 根许可 BSD-2-Clause-Patent，具体文件另核 | 独立实现接口。直接在隔离测试程序编译两版 ErhaiMemoryFdt.c、DarwinBoot 窗口头、Mu UFS 头，Mali 仅做接口头语法和布局断言 |
| jinghu-linux 与 O1-WoA-Drivers | 根许可 MIT | 仅查阅板级事实和协议，未加载驱动 |
| MiCode | 根许可 unknown，选读 DTS 常见 GPL-2.0+ OR MIT，内存头 GPL-2.0-or-later | 提取数值和资源关系，不分发上游源文件 |
| Apple XNU | 所选文件含 Apple Public Source License 提示，逐文件为准 | 首轮静态核对 pmap 与 VM，后续独立编译公开汇编子集。未应用或重分发补丁 |
| libfdt | 选读单元双许可，按 BSD-2-Clause 用于本机对照 | 独立只读测试，未加入设备产物 |

核对过的外部 Python 仅调用配置解析、移植记录验证和一加内存参考函数。对于一加的 Python 参照，固定保留回调替换为独立合成输入，没有加载其板级配置脚本。版本锁的 compiled=false 表示完整上游目标均未编译，host_only_compile_inputs 单列测试引用。

## 故障和处理

GitHub API 曾返回匿名速率限制，个别请求出现 schannel 握手中断与连接超时。没有登录。Git 树显示 MiCode 原始 dt-bindings 目录不存在 platform-specific 子目录，因此两次字面路径探测无效。已改取同提交 platform/O1/memory_layout.h 和 asic/memory_layout.h，核对头间引用及字段，完整厂商构建的 include 重定向仍未验证。

一份 Mu UFS 测试头在 curl 标准输出重试后出现重复前缀，Git 对象校验捕获差异。损坏副本保留在忽略目录，禁用拼接重试后重新取得，正确对象为 78e5835db2956b48794ab0c9b3317d29712dbbbd。已将前置校验和独立复验都保留。

初测曾暴露清单可选引用、差额常数、EFI 属性一致性、来源验证、嵌套 CPU 缓存节点和零整页边界等问题，均修复并复跑。独立 libfdt 在 MSVC 出现 22 条窄化诊断，详见 [编译位置](fdt/libfdt.json)，未改动第三方实现。本机自写 C 单元经严格告警编译或单独静态检查。
本轮修复 include 自动排序导致的 XNU bool 类型不可见，明确基础类型头与固件头的前后依赖。原 FDT 合成样本的 framebuffer 节点补齐了与 reg 一致的单元地址。原单次 PD 解析器漏检角色翻转，已在 C 和 Python 两侧修正并回归。验收程序在源码改变、缺少回归、目标不实或运行未完成时拒绝沿用旧结果。
