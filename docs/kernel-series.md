# 26C62 内核配置与补丁顺序

**真实 Format 2 解析器已确认，原样例选中了 26C62，但遗漏了架构和 OS 两层的配置及补丁清单。** [独立三层样例](../boards/jinghu/inspection-26C62-series/board.toml) 补齐两组列表，保留示例板保护，原有样例与原锁不变。本页的检查限于配置、路径和部分 CPU 补丁的文本上下文。后续[Linux 构建](xnu-host.md)从 172 项中显式选用 65 项，另行编译和链接。

## 两次只读解析

[上游配置合并](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/scripts/unixnu/profiles.py#L9-L16) 递归合并表，列表会被后续层整体替换。[配置片段读取](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/scripts/unixnu/cli.py#L124-L139) 和 [补丁顺序读取](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/scripts/unixnu/patches.py#L13-L35) 都依赖合并后的列表。核验工具以已有审阅范围内的主线解析器先后读取两个独立目录，只用只读状态查询，没有调用构建器。

| 观察项 | 原 inspection-26C62 | 新 inspection-26C62-series |
| --- | --- | --- |
| 系统 profile | 正式版 26C62 | 正式版 26C62 |
| 配置片段 | 只剩 SoC | 架构 → SoC → macOS，再接本板仅注释的 defconfig |
| 补丁清单 | 只剩 SoC 十项 | 架构 90 → 板级引用 SoC 1 → macOS 81 |
| 示例板保护 | 拒绝构建 | 拒绝构建 |

[新样例的本板清单](../boards/jinghu/inspection-26C62-series/patches/xnu/series) 与 [同名公开项目的选择](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/patches/xnu/series) 一致，保留玄戒公共层 05。该项目参考的仍是测试版，复用范围仅为这份清单的选择依据。05 的原文涉及 `osfmk/arm/pmap/pmap.c` 三个片段和 `osfmk/arm64/proc_reg.h` 两个片段，涵盖缓存属性、TLB 同步和共享范围。这里没有验证硬件内存属性。

三层配置合计十个不同选项，ArmCpu 和 ArmDTPlatform 的重复声明值一致。校验器拒绝值冲突。172 条补丁路径及其 Git 对象均在锁定索引中，另记录已缓存与缺失正文的动态数量。[检查记录](../reports/kernel-series/format2.json) 中 `cached_bodies` 表示全文可读的数量，`unique_index_entries` 仅表示路径可核对。没有对 172 项做完整的顺序应用。

## CPU 兼容性

候选 [profile.toml](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/profile.toml#L1-L40) 声明 XNU 12377.121.6，源码修订为 `ac9718fb1af618d5ce8678d0dc6e8a58f252216f`。核对对象只含该修订的 [board_config.h](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/pexpert/pexpert/arm64/board_config.h)、[start.s](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm64/start.s)、[machine_routines.c](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm64/machine_routines.c) 与 [pe_identify_machine.c](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/pexpert/arm/pe_identify_machine.c)。工具在内存中查找唯一且完整匹配的原文，遇到缺失或多义即停止该组比较。未改写源码或导出替代头文件。

| 比较 | 结果 |
| --- | --- |
| 架构基线、16 KiB 选项、Aff2 | 目标文件中的 1 + 1 + 3 个片段依次匹配 |
| 再加入 SoC 01 | 原文仍匹配。[架构第 90 项](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/patches/xnu-12377/arm64-aff2-mpidr-and-16cpus.patch#L16-L39) 在后续指令使用 Aff0 至 Aff2，已覆盖 O80 所需的 Aff1 |
| 再加入 SoC 02 | [02](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/patches/xnu/02-xring-o1-max-cpus-10.patch) 要求将核数上限从 8 改到 10，架构层已经把同一处改成 16，原文不再匹配 |
| 再加入 SoC 04 | [04](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/patches/xnu/04-xring-o1-timebase-24mhz.patch) 自身的 8 个片段都能匹配，随后 OS 时间基准定义的第一个片段失配 |
| 不叠加 SoC 04，改查 OS 层 | [频率换算](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/macos-droidvm-k27-parity.patch#L874-L903)、[整数运算](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/kperf-timebase-scale-no-division.patch)、[用户读时钟路径](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/timebase-user-scaled-read.patch#L13-L38) 在目标文件中的 8 + 5 + 1 个片段可依次匹配 |

选定路线共核对 19 个片段。其余补丁对这些文件的交叉影响仍可能改变结果。16 个 CPU 槽容纳十核的计数要求，不能证明 XNU 已正确表达实际的四个物理簇。基线中的逻辑簇上限为 2，[XNU 源码](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm64/machine_routines.c#L1247-L1267) 在不同条件下可按亲和性或性能类别分组。最终分组须结合实际预处理配置与 ADT 核对，不能直接从物理簇数推断。

时间基准有两项单独的限制。SoC 04 能在参考的 38.4 MHz 下自动选择 24 MHz。OS 路线要求明确的频率输入，当前样例不提供启动参数。按此前同处理器证据，38.4 MHz → 24 MHz 的条件比例为 5/8，OS 层某条用户态读取优化只匹配 5/4。尚不能认定 O80 的实际计数器频率或这条优化可用。

## 如何理解构建名称

| 易混淆的项目 | 实际含义 |
| --- | --- |
| `build-xnu-4k-baseline.sh` | [kernel.py](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/scripts/unixnu/kernel.py#L268-L295) 指向该通用入口。[脚本](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/scripts/build-xnu-4k-baseline.sh#L271-L303) 根据配置区分页模式。当前继承 4 KiB，单独的主机覆盖测试得到 16 KiB。硬件页大小尚未确定 |
| `iphoneos`、`ios-obj`、`ios_version = 27.0` | [系统字段转交](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/scripts/unixnu/kernel.py#L57-L70) 和 [内核构建参数](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/scripts/build-xnu-4k-baseline.sh#L857-L862) 表明内核采用 iOS 平台布局、默认 iPhoneOS SDK 及 27.0 部署目标。27.0 在此不代表桌面系统版本 |
| `macosx` 和 `XNU_TARGET_OS_OSX` | [目标选择](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/scripts/build-xnu-4k-baseline.sh#L16-L25) 由 OS profile 控制，面向 macOS 用户空间。用户空间要求 27.3 / 26C62。仅凭目标宏不能验收组件 ABI |
| `SDKROOT=macosx` | [安装头文件阶段](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/scripts/build-xnu-4k-baseline.sh#L147-L149) 使用的 SDK，与后续内核编译阶段分开 |
| `BCM2837` | 上游配置的通用机器名，无法据其判定 O80 的资源、固件或板级保护条件。架构头的前置条件没有全部满足，本工具不生成可用于编译的替代头 |
| Darwin 源基线 25.5.0 | 来自上述项目 profile 的源码版本描述。最终制品的 ProductVersion、ProductBuildVersion 和运行期 ABI 都仍缺证据 |
| Mach-O 可重定位对象 | [DarwinBoot 装载器](https://github.com/UniXNU/DarwinBoot/blob/e27fa7b0708023282b7bc9850e2b913efe96b51c/DarwinBootPkg/Driver/DarwinBoot.c#L148-L157) 检查处理器子类型和镜像种类。对象文件不能直接作为内核装载。其[启动数据布局](https://github.com/UniXNU/DarwinBoot/blob/e27fa7b0708023282b7bc9850e2b913efe96b51c/DarwinBootPkg/Driver/DarwinBoot.c#L678-L684) 按 16 KiB 对齐，不能据此决定 CPU 页大小 |

## Windows 主机能力

[主机要求](https://unixnu.com/guide/requirements) 说明了 macOS 与 Linux 两条构建路线。[候选内核脚本](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/scripts/unixnu/kernel.py#L99-L117) 的 Linux 路径要求专用 clang、Mach-O 工具、migcom、iig 和 lzfse 等，说明中的基准为 iOS 17 普通 arm64。其余路径会检查 xcodebuild，没有独立的 Windows 全内核分支。

[macOS 移植说明](https://unixnu.com/porting/macos) 还要求 Mac、Xcode 和 macOS SDK。[该分支的 CI](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/.github/workflows/macos.yml#L27-L30) 默认 Xcode 26.6，[运行镜像](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/.github/workflows/macos.yml#L80-L85) 为 macos-26。这是可参考的组合，未发现必须恰好使用 26.6 的硬性判断。

Windows 上已有 [板级可重定位对象](../reports/arm-board/build.md) 和 [XNU 独立源码单元](../reports/xnu-units/summary.md)。目标三元组与符号检查能支持进一步的离线比对，仍缺完整内核工具链、匹配 SDK、生成头和可核验的目标制品。公开 O80 项目含 [Goodix 的主机 C 接口](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/drivers/Goodix/jh_touch.h) 及 [交叉编译检查](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/tools/cross.py#L25-L40)，尚未见可直接接入本板 26C62 的完整 IOKit 驱动。

## 复跑

```powershell
python -B -m unittest discover -s tests -p test_kernel_series.py -v
python -B tools/kernel_series.py
python -B tools/kernel_series.py --sources
python -I -B -X utf8 tools/kernel_series.py --reviewed
python -I -B -X utf8 tools/kernel_series.py --reviewed --require-target
```

前两项不依赖源码缓存。第三项核对来源和文本顺序，第四项追加真实解析器的状态核验。最后一项在设备目标受阻时预期返回 2。17 项单测覆盖路径限制、清单重复、顺序、冲突、歧义、无回退选择和旧报告失效。
