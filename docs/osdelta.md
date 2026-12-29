# 26C62 公开配置复核

2026 年 12 月 29 日，目标为小米 Pad 7 Ultra O80、玄戒 O1、12 GB + 512 GB。复核范围限于公开源码和本地元数据。**26C62 有独立的社区配置，O80 原生构建和实机启动仍被阻断。**

## 主线与公开设备目录

[前后两个主线提交的差异](https://github.com/UniXNU/UniXNU/compare/988d8affbe863b62a4101cef5164b8acfd1e555e...71222d64edd2abc26488368adf49898a08c5b0ed) 共 10 个提交。本机两份 `git ls-tree` 清单有 212 条路径差异，含 4 个子模块指针。新旧主线在 macOS 27.3 下仍只有 [26C5035r 配置](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/profiles/os/macos-27.3-26C5035r/profile.toml#L1-L40)。两个主线快照与社区分支中的测试版 profile 均指向同一 Git blob。

[设备索引](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/devices.toml#L2618-L2631) 新增 jinghu，固定引用 [yanghoalin/UniXNU-jinghu](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/board.toml#L1-L22) 的 `8fd49e15ecb4`。这个公开仓库独立于本地同名工程。[主线设备记录](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/docs/.vitepress/device-records/jinghu.toml#L1-L20) 与公开仓库都选择测试版。公开板设为 `example = true` 和 16 KiB 页面，[其所锁主线](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/sources.json#L1-L9) 为 `ef97191f9624`。本地检查板未显式指定页面大小，解析时继承 4 KiB。两组数值都不能决定最终实机页大小。

[公开 target.toml](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/target.toml#L1-L34) 对应 O80 12+512 和 `OS4.0.6.0.XOXCNXM`。其中 Android MemTotal 为 11,837,944 KiB，换算约 11.290 GiB。该文件同时将实时内存图、分区布局检查和启动测试标为 false。Android 的这条记录不能证明 XNU 接管量或日常空闲量，本次没有读取平板。

## Issue #430 指向的四个分支

[作者的公开补充说明](https://github.com/UniXNU/UniXNU/issues/430#issuecomment-8040405648) 涉及小米 Pad 6S Pro（sheng，SM8550）。作者报告的 ChatGPT、Codex 授权结果只适用于其测试场景。四个分支名均为 `feat/macos-27.3-26C62`，复核固定在以下提交。

| 仓库及固定版本 | 可核对内容 | 限制 |
| --- | --- | --- |
| [myendless1/UniXNU · bc32834191fd](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/profile.toml#L1-L40) | 27.3、26C62、arm64e、macosx 和独立 KernelCache 摘要 | `os.abi` 为空 |
| [myendless1/XnuPrelink · a16e1e59edf4](https://github.com/myendless1/XnuPrelink/blob/a16e1e59edf494ceb82bf96279b5aa942d7d89e2/fixtures/fileset-26C62-symbols.json) | 一份符号夹具的输入摘要与正式版相符 | 未运行预链接 |
| [myendless1/UniXNU-sheng · d826b1de9a32](https://github.com/myendless1/UniXNU-sheng/blob/d826b1de9a32c31aec90f060b6983eaa5e3aa622/board.toml#L221-L234) | 有正式版 defconfig，且 [运行期配置](https://github.com/myendless1/UniXNU-sheng/blob/d826b1de9a32c31aec90f060b6983eaa5e3aa622/board.toml#L555) 指定 26C62 | [默认选择](https://github.com/myendless1/UniXNU-sheng/blob/d826b1de9a32c31aec90f060b6983eaa5e3aa622/board.toml#L1-L14) 仍为 iPadOS，硬件为 SM8550 |
| [myendless1/QcaBluetooth · c5d4b3061b93](https://github.com/myendless1/QcaBluetooth/blob/c5d4b3061b930b7a04be6116d2bb34b3e5844249/tools/native_macos27_26c62.py) | 树中有 26C62 命名的适配脚本 | 未发现上述 KernelCache 摘要字面值，未验证 O80 蓝牙硬件 |

复核 [主线版本选择规则](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/scripts/unixnu/profiles.py#L19-L43) 后，使用本地工具对相同规则做静态重放。候选分支与当前主线的解析器 blob 一致。

| 选择器 | 上游主线 71222d64 | 社区候选 bc328341 |
| --- | --- | --- |
| `macos-27` 或 `macos-27.3` | 测试版 26C5035r | 两项匹配，不能唯一选择 |
| `macos-27.3-26C62` | 缺失 | 唯一指向 26C62 |

本地四层检查依次读取架构、玄戒公共层、候选系统配置和本地板描述，仅模拟选择完整 profile 名。得到 `ipsw.version = 27.3`、`ipsw.build = 26C62`，没有 O80 的 `payload.runtime.build`、正式版 defconfig 映射或已验证的组件 ABI。板级当前仍为检查示例。没有改写默认系统、原锁或原始源码。

## 依赖与 ABI 证据

两种 profile 均声明 XNU 12377.121.6，源码修订 `ac9718fb1af618d5ce8678d0dc6e8a58f252216f`，Darwin 字段为 25.5.0。这些字段描述项目所采用的内核基线，无法据此证明 Apple 正式版内核或 O80 已运行。候选 KernelCache 摘要及 [三个用户空间映像的声明摘要](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/profile.toml#L228-L235) 全部区别于测试版。没有获取或核对任何系统映像。

- [IOAccelerator 的 1 份声明](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/scripts/data/ioaccelerator-base-abi-26C62.json)、XnuPrelink 的 1 份声明、[sheng 的 8 份声明](https://github.com/myendless1/UniXNU-sheng/tree/d826b1de9a32c31aec90f060b6983eaa5e3aa622/scripts) 共 10 份 JSON，均声明 `7e467fe71f477b9ccdb9aa6381f0531cf604d407d7df9cbdf69d4e95937b109e`。这些声明提供了版本关联信息，不能证明各组件已经通过运行期 ABI 验证。
- 公开只读查询仅摘录仓库角色、文件路径、Git blob、摘要字段名和摘要值到 [ABI 声明](../fixtures/osdelta/github-abi-claims.json)。离线重放校验这些摘录与锁定树及候选摘要的一致性。未保存整张 ABI 表、地址或二进制偏移，离线重放也不会再次向 GitHub 取数。
- 父树中的 `kits/XnuPrelink` 与 sheng 的 `drivers/QcaBluetooth` 均为 160000 gitlink，提交分别等于表中的两个 fork。两份模块声明仍指向 [官方 XnuPrelink](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/.gitmodules#L52-L54) 和 [官方 QcaBluetooth](https://github.com/myendless1/UniXNU-sheng/blob/d826b1de9a32c31aec90f060b6983eaa5e3aa622/.gitmodules#L16-L18)。未确认这些提交可从官方远端自动获取。
- 候选父树相对当前主线的五项组件中，ArmDTPlatform 指针相同，ArmCpu、DarwinBoot、GopFramebuffer、XnuPrelink 四项不同。DarwinBoot 从上游的 `e27fa7b07080` 变为候选的 `28bf7aead2e1`。不混用这两组依赖。完整指针见 [JSON 结果](../reports/osdelta/summary.json)。

## 内存差异

[候选补丁序列](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu/series) 保留了主线条目的顺序，相对 [主线序列](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/profiles/os/macos-27.3-26C5035r/patches/xnu/series) 增加四项。两个排除与接管补丁分别在旧主线、新主线、候选分支间保持同一 blob，先排除再接管。

- [窗口外内存接管](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/window-outside-memory-adoption.patch#L313-L418) 限制区间终点不高于 `gPhysBase`，最多 64 段，映射窗口跨度上限 4 GiB。低位 Bank0 仍缺少本机所有权证明，高位 Bank2 不能经该补丁接管。
- [引导器内存统计](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/memwired-booter-size-accounting.patch) 在非 SPTM 分支处理已知 `memSizeActual` 小于跨度时的无符号下溢。离线算例使用 8 GiB 合成跨度、16 MiB 排除量，修正后的引导器统计量为 0，增加的物理内存同样为 0。对缺失或为零的实际值，本工具返回未知，不模拟其他代码分支。
- 其余三项分别处理 [共享虚拟区](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/macos-shared-region-size.patch)、[换入 I/O 优先级](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/macos-swapin-io-priority.patch) 和 [统计警告限流](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/host-vm-stats-count-ratelimit.patch)。没有发现新的高位物理内存接管路径。

## 在工程根目录复跑

```powershell
python -B -m unittest discover -s tests -p test_osdelta.py -v
python -B tools/osdelta.py
python -B tools/osdelta.py --check-cache --report
python -B tools/osdelta.py --require-target
```

前两项仅需工程工具和 [静态摘录](../fixtures/osdelta/github-20261229.json)、[ABI 声明](../fixtures/osdelta/github-abi-claims.json)。第三项需要本地已锁定的八棵源码树，并重建 [报告](../reports/osdelta/summary.md)。第四项在正式版受阻时预期退出 2。损坏或漂移的证据也返回 2，附加 `--report` 会以无效状态替换旧报告。测试共 24 项，覆盖错误构建号、摘要错配、指针漂移、跨板误用、内存统计边界和报告失效。

工具为本地独立实现，复用工程原有元数据解析器。未导入、执行或移植第三方驱动代码。三个 myendless1 项目的许可证文件标识 BSD-2-Clause-Patent，QcaBluetooth 的许可文件列出 GPL-2.0，公开 jinghu 仓库标识 MIT。具体文件的授权范围在移植前还需逐项核对。
