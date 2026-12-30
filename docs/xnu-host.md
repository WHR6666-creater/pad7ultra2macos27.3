# 在 Linux 上复建 Pad 7 Ultra 的 ARM64e XNU

面向小米 Pad 7 Ultra（jinghu / O80，XRING O1，12 GB + 512 GB）。本页记录电脑上的源码构建和文件检查。没有在平板或模拟器上运行内核，也没有生成可启动的 macOS 系统。

[板级配置](../boards/jinghu/host-26C62/board.toml) · [工具入口](../tools/xnu_host/run.py) · [18 个源码提交](../tools/xnu_host/sources.lock) · [链接记录](../reports/xnu-host/link.json) · [复编记录](../reports/xnu-host/repeat.json)

下文保留 24 个模块的基线，便于独立复查。新增的 30 模块内核、正式版原始组件核验和预链接缺口见[扩展构建](bringup.md)。

## 这次构建的是什么

| 项目 | 实际选择 |
|---|---|
| 目标用户空间 | macOS 27.3 正式版 26C62。解析完整 profile 名称，复查版本与构建号 |
| 公开内核源码 | [Apple XNU 12377.121.6](https://github.com/apple-oss-distributions/xnu/tree/ac9718fb1af618d5ce8678d0dc6e8a58f252216f)，内核版本字符串为 Darwin 25.5.0 |
| 适配层 | [26C62 对应的 UniXNU 分支](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/profile.toml)提供部署参数、macOS 目标和部分 Darwin 26 接口 |
| 内核格式 | 64 位 Mach-O，ARM64e，MH_EXECUTE。使用 iOS 平台的链接布局与 27.0 部署字段，编译宏为 XNU_TARGET_OS_OSX。SDK 字段是构建参数，未取得 Apple SDK |
| CPU 与页 | 16 KiB。编译参数与生成的 assym.s 中 PGSHIFT、PGSHIFT_NUM 均核实。平台和 CPU 代码来自 ArmDTPlatform 与 XRING O1 的 ArmCpu |
| 编译与链接 | Ubuntu 24.04.5 x86-64，Clang 18 引导自建 Clang 24.0.0git，ld64-956.6，MIG 和 IIG。无全局工具替换 |
| 发布范围 | MIT 原创工程、版本索引、测试与去标识化核对结果。完整内核和库只在本机保存 |

26C62 指适配目标。上游 profile 说明该版原厂内核为 13432.61.2。2026-12-29 复核 [Apple 的标签](https://github.com/apple-oss-distributions/xnu/tags)，可取得的最高版本为 12377.121.6。主机只能验证所选源码和编译参数，另已核对同版参考缓存和具名引用，对接原版用户空间仍缺少完整的符号和 ABI 证据。

### 参考项目与差异

[另一套 7 Ultra 工程的链接记录](https://github.com/wenjinliuu/Xiaomi-Pad-7-Ultra-OS/blob/8ba3bf8f31b0f699b73127fec9ac8d41fba67596/docs/runs/2026-12-29-H3-4-2.md)给出了 Linux 链接路线。它参考的是 26C5035r 和 176 项补丁。本工程保持自己的板型、输入和核验程序。构建时仅在本地副本使用该固定提交的 Clang 四参数指针认证、cc_kext 目标架构、ArmCpu 可选睡眠钩子三项兼容改动。未取用其设备地址、分区或固件。

[参考项目随后归档](https://github.com/wenjinliuu/Xiaomi-Pad-7-Ultra-OS/blob/a52654dd729b2db812ef75081266db1ba7b67425/docs/runs/2026-12-29-archive.md)。作者没有找到其国行设备可以使用的官方 Bootloader 解锁途径，也未连接实机。归档提交只变动说明文件。具体设备的官方启动和恢复条件仍需独立确认。

- 保留[原 172 项顺序核对](kernel-series.md)。另建[65 项显式清单](../boards/jinghu/host-26C62/patches/xnu/series)，每项先检查再应用。核对补丁后 Git 树以及 Linux 头文件、构建规则适配后的 Git 树。使用第 146 项低地址接管逻辑，没有放宽原来的逐片段行号检查。没有证明全量 172 项可用。
- 只接受本板选择的 XRING O1 pmap 变化。排除会放宽代码签名、启动约束、沙箱权限的选项以及参考方案的共用 PAC 密钥设置。Linux 的六个主机辅助程序只接受 x86-64 ELF 格式核验，不给目标内核签名。保留内核自身 PAC 接口、函数指针类型区分和 PAN。硬件密钥管理、异常切换和寄存器适用性尚未验证。
- XNU 的 BCM2837 是这条上游构建路径使用的通用机器配置名称。未从名称推导硬件地址。示例板仍为 `example = true`，没有启动参数包、卷标识或可刷镜像。
- 主机只链接公开源码。未下载或编译受限的 corecrypto 源码，不提供替代密码回调。运行期需要的原有提供方、受信组件和相应预链接仍然缺失。链接器无未定义符号无法验证动态注册。
- 24 个本工程模块用 ARM64e 内核参数编成静态库，核对每个对象及其 46 个接口在最终映射中的位置。它们处理传入的副本或合成事件。链接成功不能说明硬件已匹配、产生中断或执行设备 I/O。睡眠钩子未接入。
- 保留上游告警，包括头文件搜索路径、缓冲区使用、部分可选平台库和框架目录缺失等。未将整套 XNU 当作零告警构建。原创板级 C、ArmCpu 与 ArmDTPlatform 使用严格告警检查。

## 本机怎样复查

如只查看已发布记录，在仓库根目录使用 Python 3.11 或更高版本。第一条读取链接记录和已知输入，第二条核对公开快照并运行便携回归。不会运行目标内核。

```text
python -B -X utf8 tools/xnu_host/evidence.py
python -B -X utf8 tools/check_public.py --test
```

附加 `--require-boot` 会返回 2，表示实机门槛未满足。检查器返回 1 则指输入损坏、不一致或缺失。

### 从源码开始

复建在 x86-64 Linux 普通用户下运行。使用有足够空间的 Linux 原生文件系统。可使用专用的 WSL 2 Ubuntu，在 Windows 挂载盘之外放编译中间文件。需要 Python 3.12、允许普通用户使用 bubblewrap 的 Linux 环境及以下 Ubuntu 构建包。若宿主不支持隔离，工具会停止。请保留宿主的安全设置。

```text
build-essential pkg-config gcc g++ make flex bison git patch bzip2 cpio rsync curl wget ca-certificates
tcsh unifdef cmake clang-18 lld-18 llvm-18-dev libclang-18-dev ninja-build python3 python3-dev xz-utils
libssl-dev libbsd-dev libxml2-dev uuid-dev zlib1g-dev device-tree-compiler m4 autoconf automake
libtool libtool-bin liblzma-dev bsdextrautils libblocksruntime-dev bubblewrap bc file time mtools
```

先确认[来源和第三方条款](../THIRD_PARTY_NOTICES.md)，尤其是未见根许可证的参考补丁。构建脚本不安装软件。只在明确给出 `sources --download` 时通过 HTTPS 取锁定的公开源码，包含体积较大的 LLVM。已有本地缓存时用 `sources --mirror /path/to/mirrors` 替代该步，目录下按锁文件第一列命名为 `name.git`。本次独立复建用的就是镜像目录。不会自动递归获取子模块。

```bash
LAB="$HOME/jinghu-host-26C62"
python3 -B tools/xnu_host/run.py sources --lab "$LAB" --download
python3 -B tools/xnu_host/run.py compiler --lab "$LAB"
python3 -B tools/xnu_host/run.py tools --lab "$LAB"
python3 -B tools/xnu_host/run.py build --lab "$LAB" --name first
python3 -B tools/xnu_host/run.py build --lab "$LAB" --name second
python3 -B tools/xnu_host/compare.py "$LAB/runs/first/26C62" "$LAB/runs/second/26C62"
```

准备源码之后，工具链与内核构建都在断网命名空间中进行。编译器构建需要新目录，内核复编使用新的 `--name`。用 `check` 可单独重跑编译器、IIG 与板级回放，用 `audit` 加已有运行名称可重新核验最终产物。日志保留在本地 `tool-work/logs` 与 `runs/<name>/logs`。

以下命令只读取本地未剥离的 Mach-O 文件，并以该轮报告为准检查。内核即使能链接也不能被直接用于启动。

```bash
D="$LAB/runs/first/26C62"
K="$D/tree/build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/mach.development.bcm2837.unstripped"
python3 -B tools/xnu_host/evidence.py --report "$D/audit.json" --kernel "$K"
```

## 验证边界

1. 编译器通过 C 和 C++ 类型内建函数、指针认证指令生成和无效限定符拒绝测试。IIG 原输入的 213 项对照全部匹配。目标版 210 项匹配，另外 3 个输出对应 IOUserServer 新增的 Panic 接口和长度常量。单独在临时对照组换回旧接口后 213 项再次匹配。新接口的方法编号、参数上限和分发代码已检查，尚无同版 Xcode 对照。
2. 逐条核对 1,088 份链接清单条目及其参数，另核 4 个链接辅助对象与 6 份归档的 37 个成员。第一遍内核和带板级库的第二遍产物必须不同。独立 Mach-O 读取器、LLVM 工具和 ld64 映射共同核对入口、代码段、符号来源及未定义符号。反例只改内存副本，无损坏文件落盘。
3. Linux GCC 和 Clang 分别回放 46 个接口的 127,767 次主机调用。核对 Windows 对照结果的摘要。重复调用不计为额外单元测试。两次编译以固定来源时间和容器内路径控制版本字段，复编结论仅适用于所记录环境。
4. 内存排除与窗口外接管相关符号已链接。低区和高区所有权、DMA 可达性、可交接页和运行时空闲量没有因此改变。Bank2 授权增量仍为零。启动链、屏幕、输入、存储、GPU、无线、PD/PPS 和应用均没有实机验证。见[到手当天的核对清单](tomorrow.md)。
