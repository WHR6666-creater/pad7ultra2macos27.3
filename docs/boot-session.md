# 同轮固件到 XNU 交接核对

本入口只处理电脑上的已脱敏记录。DarwinBoot 结构与 ARM64 XNU 的字段偏移经过[两套头文件编译断言](../tests/native/arm_boot_layout.c)。本轮没有从平板采集任何记录，也没有生成启动树、引导器或可启动映像。

## 一轮记录的边界

[输入程序](../tools/boot_session.py)复用[完整内存交接](handoff-record.md)的七份文件及 `record.json`。再读取同目录的 `boot-view.json` 和以下四份固定文件。两个清单均需来自独立可信通道的 SHA-256。它们只能检测内容变化和跨轮混用，不能证明提交者身份或材料真实。

| 离线副本 | 核对点 |
|---|---|
| `boot-args.redacted` | ARM64 小端、版本 2、长度 1152。命令行的 1024 字节必须清零。机型及标志保留字段按当前选取的加载器零值路径检查。不读取其中的地址 |
| `chosen.adtview` | 只保留根和 chosen 的紧凑小端投影。节点头 8 字节，属性头 36 字节，值按 4 字节对齐。只接受 name、dram-base、dram-size 及 darwinboot-memory 的 size、floor、excluded、outside 字段。原树长度独立复核。不能把 Android 的大端 FDT 当作 ADT |
| `auto.efi-record` | 单独记录自动窗口计算所用描述符。配置路径的比较值也需同轮图，不能猜测曾执行自动分配 |
| `before.efi-record` | 首段分配前的排名图。与自动图、退出启动服务时最后被接收的 `efi.bin` 分别核对。三图的步长、版本及字节序由同一次记录声明 |

清单版本为 `jinghu-darwinboot-view-v1`。字段包括 schema、identity、record_sha256、stage、files、selection、layout、xnu_outside。完整格式由[只在内存中构造的合成样例](../tools/boot_session_demo.py)和[独立负例](../tests/test_boot_cross_audit.py)展示。清单不提供任意路径。只接受已验证为 d205621 的特定 O80 交接格式，运行期标识与完整 XNU 记录一致。layout 包括已知的内核虚拟范围、物理首址、首段使用终点、原树长度、两张原始表的槽位数和 GOP 参数。xnu_outside 单独提供 DRAM 边界、接管开关、额外保留区、接管页、拒绝页及报告值。原始启动参数、联系方式、序列号及私有内容均不得放入。

## 支持的保守子集

- 只核对可证明的首选连续首段。三张图须满足稳定归属，允许描述符顺序及切分变化，首段由 Conventional 转为 LoaderCode。要求写回能力，拒绝运行时或未知属性。任意未知重试、额外回收、所有权漂移和不可解释的加载器区域都阻断。该子集可能拒绝有效但证据不足的真实记录。
- 只采用两张表各 1 到 64 槽的子集。加载器的区间对是基址和长度，未用槽全零。超容量时按最小间隔合并排除段，窗外选最长段再排序。前期 [window.model](../tools/window.py) 的规划器仍在容量不足时直接拒绝，两者用途不同。
- GOP 必须为 BGRX8，显示范围由 O80 Display Reserved、同轮显示所有者及每张图的 EFI 保留描述符共同覆盖。核对帧缓冲、步幅、分辨率、位深、虚拟树指针和剩余首段容量。没有访问帧缓冲。
- 显式区分配置窗口、自动候选、最终传入、扣除固件保留段后的字节和 XNU 整页。4 KiB 颗粒的孔在 16 KiB 模式下可损失额外 12 KiB。窗外表先保留高低两个方向，高尾不加到低地址页。DRAM 界限来自对应 ADT 字段，不能直接代入零售内存标称值。
- 低位还须排除保留段和不完整页，核对页表覆盖宽度及 64 个槽，并要求管理区间与接管页数一致。报告上限只影响被显示的增量。所有管理区间排除引导首段，空闲统计来自独立的较晚记录。Bank2 不进入候选区。
- 所有命中仅说明结构和计量相符。程序不会把候选字节升格为设备可用量。无任何内存映射、页面探测、DMA 操作或设备授权。

## 如何复核

```powershell
python -B -X utf8 tools/boot_session.py
python -B -X utf8 tools/boot_session.py --require-device
python -B -X utf8 tools/boot_table_oracle.py
python -B -X utf8 tools/xnu_window_oracle.py
python -B -X utf8 tools/boot_session_native.py
```

第二条应返回 2。后三条依赖已审核源码或已验证的主机构建，可由 `tools/verify_all.py --sources` 顺序完成。使用已有材料时，`--capture` 只接收本地目录，`--record-sha256` 和 `--view-sha256` 分别绑定两个清单。普通运行不触碰该目录。失败时无地址和原字段回显。

[八组对账](../reports/boot-session/summary.md) · [双编译器逐位对照](../reports/boot-session/native.md) · [DarwinBoot 上游对照](../reports/boot-session/oracle.md) · [XNU 区间对照](../reports/boot-session/xnu-ranges.md) · [低区 C 实现](outside-native.md)

## 参考范围

[DarwinBoot 固定版本](https://github.com/UniXNU/DarwinBoot/blob/e27fa7b0708023282b7bc9850e2b913efe96b51c/DarwinBootPkg/Driver/DarwinBoot.c)提供选择、布局与最终图语义。[XNU arm_init.c](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm/arm_init.c#L560-L570)读取 chosen 下的 DRAM 范围。来自候选分支的[排除区](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/window-memory-excluded-ranges.patch)与[低区](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/window-outside-memory-adoption.patch)只抽取锁定的七个纯区间函数在 Windows 内存数组上做对照。代码片段与原 BSD-2-Clause-Patent 许可保留在工程本地 build 目录。未编译物理探测部分，也没有修改原始源码。
