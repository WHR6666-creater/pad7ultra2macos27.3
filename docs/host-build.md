# 主机可复算的构建范围

目标始终为 O80 12 GB + 512 GB 直接运行 macOS 27.3 正式版 26C62。当前没有启动镜像。Windows 主机工具与后续新增的专用 WSL 2 Ubuntu 编译环境均限本工程使用。[Linux 内核构建](xnu-host.md)现已链接 ARM64e XNU，未执行内核。

## 起点和结果

1. [架构、设备和系统三层检查板](../boards/jinghu/inspection-26C62-series/board.toml)保留示例保护。[配置核对](kernel-series.md)确认最终 ProductBuildVersion 为 26C62。合并时后续层会替换列表，原先只检查了系统选择器。新样例单独列出三层，实际解析器核对 90 个架构项、1 个 SoC 项和 81 个系统项。旧样例仍保留作对照。
2. [内存项核对](kernel-memory.md)限定 22 个条目、95 个片段。第 146 项第 22 段新起点写为 2667，按前文净增量推得 2668。严格检查保留这一行差异。[Git 对照](kernel-gitcheck.md)只对独立计数声明测试偏移查找。该对照程序不应用第 146 项。独立 Linux 构建已在 65 项清单中实际应用它，原有的坐标差异依然记录。
3. [三套板级库](../reports/arm-board/build.md)以 freestanding C11 编译，自写驱动只用传入的内存副本。每个目标有 24 个板级对象和 46 个公共入口。另编 C++17 调用端与布局探针，逐项核对 Mach-O CPU 类型、部署平台、外部定义和引用、归档成员以及 Darwin 符号索引。Apple 用户空间目标为 ARM64 与 ARM64e 两套 macOS 27.3 对照。第三套复现候选内核使用的 arm64e 平台参数、27.0 部署版本及 XNU_TARGET_OS_OSX 宏，用户空间目标不变。
4. [Apple XNU 公开源码子集](../reports/xnu-units/summary.md)每套 8 个未改动的 ARM 汇编或数据单元。覆盖复制、清零、全零判断与 WKdm 4/16 KiB 压缩解压。只做目标文件和归档检查。板级符号表里的 memcpy、bzero 可找到同名实现，栈保护依赖保留。没有链接内核。缺处理器配置的私有头探针如期失败，公开模式的字符串对照不进入库。
5. [UEFI 引导侧](../reports/uefi-units/summary.md)独立编译 13 个 AArch64 COFF 对象。类型来自 Mu-Silicium 固定的 Mu_Basecore 头文件。用同提交的 X64 头和本工程三个无硬件操作的本地缓冲区函数做独立回放。没有构建 EFI 镜像，没有把一加或 7S Pro 的资源地址写入 O80 配置。
6. [重复构建](../reports/arm-board/repeat.md)在同机独立输出目录内重新编译并逐字节检查 114 个 Mach-O 文件、探针及归档，其中含 6 份静态库。另有 13 个 COFF 文件独立重编，时间戳为真实生成时间，另存忽略这 4 字节的摘要。两组不累加为同一种校验。
7. [整板回放](../reports/host-board/matrix.md)在 MSVC 与 Zig 内的 Clang 两份 Windows x64 库上各调用全部 46 个入口。每套 127,767 次调用，结果一致。[交接参数反例](../reports/boot-session/native.md)另核对空指针、截断、逐位变动、绑定和失败输出清零。测试入口有重叠，不能将这些调用次数相加作为用例总数。
8. [ARM 整数回放](arm-replay.md)进一步用编译后的部分函数做离线对照。跨三个目标选出 14 个不同入口，每套主机基准共 3,548 次比对。未对两个 ARM64e 目标中的认证调用帧作模拟。
9. [设备树保留方式对照](table-route.md)独立检验两类副本和三个交接时点。类型 9 在本地路径成立，缺少入口参数 HOB 的原路径仍全部拒绝。

## 本地复跑

本工程已经保存经验证的编译器、受限源码缓存和编译结果。在工程根目录使用下列命令。

```powershell
python -B -X utf8 tools/verify_all.py
python -B -X utf8 tools/verify_all.py --sources
python -B -X utf8 tools/audit_delivery.py
```

第一条包含无 refs 及构建输出的临时副本回归。若工程已有核过摘要的独立 DTC，两次单元测试均在子进程中使用它。第二条在本地核对参考树、构建测试工具和目标对象，再重放全部对照。第三条只在两轮测试与当前代码匹配时确认主机结果。[实际命令和退出码](../reports/tests.md) · [离线命令](../reports/tests-offline.md) · [逐文件指纹](../reports/delivery.json)

只查构建问题时可依次使用以下子步骤。命令不会抓取网络资源，前提是保留本机现有参考缓存。项目专用 Zig 验证还用到 PyNaCl。单独在没有参考缓存的副本中可运行标准库回归。

```powershell
python -B -X utf8 tools/zig_portable.py
python -B -X utf8 tools/arm_objects.py
python -B -X utf8 tools/uefi_objects.py
python -B -X utf8 tools/host_board.py
python -B -X utf8 tools/fdt_policy.py --native
python -B -X utf8 tools/span_bounds.py --native
python -B -X utf8 tools/board_matrix.py
python -B -X utf8 tools/arm_replay.py
python -B -X utf8 tools/xnu_objects.py
python -B -X utf8 tools/repeat_build.py
```

| 目录或材料 | 用途 |
|---|---|
| `build/arm-board/{arm64,arm64e,arm64e-profile}/libJinghuBoard.a` | 每套为独立板级静态库，无内核入口 |
| `build/xnu-units/{arm64,arm64e,arm64e-profile}/libXnuMemorySubset.a` | 仅含公开 XNU 内存相关子集 |
| `build/uefi-units/AArch64/` | 编译对照对象，未链接任何 UEFI 镜像 |
| `build/host-board/` | 本机 x64 测试库，不在平板执行 |
| `reports/private/` | 本地日志，剔除用户目录和常见标识，Git 忽略 |

## 从主机链接到设备启动仍缺什么

- Windows 下的 Zig 仍只用于对象检查。另一套 Ubuntu 环境已从源码构建带 XNU 内建函数的 Clang、生成头和链接工具，[终链与复编](xnu-host.md)保留独立记录。没有取得匹配的 Xcode、专有 SDK 或预链接组件。另见[UniXNU 构建条件](https://unixnu.com/guide/requirements)和[macOS 说明](https://unixnu.com/porting/macos)。
- 已核对[26C62 版本清单和五份原始组件](bringup.md)。未完成系统预链接，仍缺用户空间与内核 ABI 观测。主线 26C5035r、候选 26C62 和一加更新使用的 26C91 分别报告。本工程不分发 Apple 组件、密钥或设备固件。
- 当前 CPU 参数、内存范围、GOP 和 DMA 日志均为合成数据。未采用猜测的 MMIO、IRQ、启动槽、分区、卷标识、时钟或设备树值。O80 的 [FDT 和入口 HOB](entry-source.md) 与 [UEFI 表类型](table-route.md)尚有独立缺口。确认用户设备规格也不会解除这些阻断。
- 设备启动、内存长期稳定性、WindowServer、Mali G925 硬件合成、120 Hz、深睡恢复、应用、日常功耗和真实充电均未验证。设备操作需要另外授权。
