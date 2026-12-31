# 小米 Pad 7 Ultra 的扩展内核与启动交接

**当前没有可供平板启动的 macOS 镜像。** 本次在电脑上编译并链接了内核，核对了正式版原始组件，并在 QEMU virt 中执行了真实的 EFI 应用、退出启动服务、DarwinBoot 汇编入口和自编 XNU。[内核在早期初始化后停机](dual-boot.md)，尚未进入驱动匹配和桌面。尚未完成系统组件预链接、固件实机交接和设备驱动注册。无实体设备参与本轮工作。

[本板源码](../boards/jinghu/bringup) · [验证程序](../tools/bringup) · [逐项进度](../reports/status.json)

## 两份内核各自证明了什么

两组使用同一份[配置](../boards/jinghu/host-26C62/board.toml)、同一组已审查补丁和相同编译器。两者沿用最初 12 GB + 512 GB 的构建基线。扩展构建的主规格是 16 GB + 1 TB，原规格继续回归。配置保留 `example = true`。公开 XNU 12377.121.6 在本工程报告 Darwin 25.5.0。两份内核均启用 `XNU_TARGET_OS_OSX`，面向 arm64e、16 KiB 页，Mach-O 部署字段为 iOS 27.0。

| 本机验证项 | 原构建 | 扩展构建 |
|---|---:|---:|
| 板级 C 模块 | 24 | 37 |
| 可追溯到原对象的板级接口 | 46 | 70 |
| XNU 文件清单对象 | 1,088 | 1,088 |
| 辅助对象 | 4 | 4 |
| 静态库及成员 | 6 库、37 个成员 | 7 库、50 个成员 |
| 内核未解析符号 | 0 | 0 |
| 未剥离的内核文件 | 22,365,176 B | 22,399,648 B |

扩展构建保留六个原库。新增的 `libO80Checks.a` 包含十三个模块、二十四个接口，涉及十核指针认证、引导参数和内存表回放、容量核对、定时任务合并、空闲与频点选择，以及显示缓冲增量拷贝。新模块包括启动回调、双系统、OLED 刷新、环境光、色阶、音频与休眠。两轮编译从独立目录开始，内核、链接表和审计文件逐字节相同。编译仍会出现上游警告。全部接口已通过链接来源检查。只有部分代码已在虚拟固件和自编内核中执行，未在 O80 上调用。

[原构建](../reports/xnu-host/link.json) · [扩展构建](../reports/bringup/kernel.json) · [独立构建对照](../reports/bringup/repeat.json)

## Apple 正式版组件

从[固定版 UniXNU 配置](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/profile.toml)确认来源。参考系统是 macOS 27.3 正式版 26C62。只从 Apple 恢复包分段读取所需文件，未安装系统。两份版本记录相符，198 条构建身份中按产品、板号、芯片和变体找到唯一记录。Mac17,11 / k114cap 是参考缓存对应的 Apple 机型，不能拿它的设备树替换 O80 设备树。

- `SystemVersion.plist`、`BuildManifest.plist` 均以固定长度和 SHA-256 核对。
- KernelCache、DeviceTree、StaticTrustCache、Cryptex1 的 SystemTrustCache 和 AppTrustCache 共五项，各自通过清单 SHA-384、长度、类型和文件摘要检查。此处只核对一致性，未执行 Apple 的签名验证流程。
- 两次独立解压非加密内核缓存，124,583,936 字节逐一相同，摘要与配置相符。原版缓存中读到 Darwin 27.3.0、XNU 13432.61.2。核查时 [Apple 公开源码标签](https://github.com/apple-oss-distributions/xnu/tags)中最新可见的是 12377.121.6。保留确切的版本差异。
- 原版组件、解压缓存、内部地址对照表和上游代码都留在本地。[输入核对](../reports/bringup/restore.json)只保存必要的元数据。

## 为什么预链接仍受阻

[解析器](../tools/bringup/prelink.py)使用固定版 [XnuPrelink 的只读 Mach-O 读取部分](https://github.com/UniXNU/XnuPrelink/blob/a16e1e59edf494ceb82bf96279b5aa942d7d89e2/kc_image.py)。独立核查引用归属、名称、外部可见性、代码与数据类别和声明依赖。多个引用位置可以指向同一目标。仅接受能在原始符号起点确定的唯一同名定义，不猜测无名称目标。下面三行是同一缓存的不同范围，不能相加。

| 范围 | 元数据条目 / 有可执行映像 | 声明依赖 / 选集外 | 引用位置 | 唯一目标 | 同名代码 / 数据 | 未匹配 |
|---|---:|---:|---:|---:|---:|---:|
| 上游配置 | 91 / 82 | 606 / 5 | 245,871 | 3,145 | 2,894 / 249 | 2 |
| 保留根组件全部声明依赖 | 99 / 90 | 677 / 0 | 276,613 | 3,202 | 2,944 / 255 | 3 |
| 完整缓存 | 391 / 369 | 2,903 / 0 | 685,198 | 3,862 | 3,436 / 287 | 139 |

73 个根组件经上游四个排除项形成 91 项选集。相对于完整声明依赖，一共少 8 项。选集外的 5 条依赖均有原始跨组件引用。这些记录不能直接算作 5 个启动故障。上游配置中缺少名称的目标有两个，完整依赖另缺一个具名接口。扩展版和旧版统计相同。没有为使检查变绿而删除未通过的记录、增加假实现或输出待刷文件。

### 交叉核对选集

[跨组件核对](../tools/bringup/edges.py)对原版缓存中的每个引用位置和目标分别确定映像归属。共 1,017,558 处，其中 71,586 处来自原版内核，其余为扩展内部 213,062 处、扩展到内核 685,198 处、不同扩展之间 47,712 处。原版内核没有参与本工程的链接，因此不会沿它的出向引用扩大选集。上表的“引用位置”仅统计扩展到内核这一类。

| 范围 | 不同扩展之间的引用位置 | 不同的引用方与提供方组合 | 指向选集外的组合 / 位置 |
|---|---:|---:|---:|
| 上游 91 项 | 6,535 | 124 | 5 / 8 |
| 完整声明 99 项 | 7,530 | 148 | 0 / 0 |
| 全部 391 项 | 47,712 | 787 | 0 / 0 |

从 91 项开始，每轮只跟踪扩展之间的已记录引用。第一轮增加 4 个提供方，第二轮再增加 4 个，之后不再增加。逐项比较两种方法得到的集合，成员完全相同。仅成员数相同时无法通过核对。99 项范围里，148 对跨组件引用都能找到直接声明。在整个缓存里另有 17 对、120 处不对应直接声明。这些记录可能涉及间接依赖，需要分别查证。

这里检查的是静态记录，不能确定代码实际执行路径、可替代性或 O80 硬件是否提供同等服务。没有修改选集或系统组件。仓库只保存聚合计数，复测见[独立用例](../tests/test_bringup_edges.py)。

[版本检查](../tools/bringup/bundles.py)在本地编译[公开 XNU 的版本解析函数](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/libkern/OSKextVersion.c)，与独立解析器对照 225 种实际版本字符串。369 份映像均为 arm64e 内核扩展，入口与段布局的对应关系可定位。原始缓存内全部 2,903 条声明按提供方版本范围检查，没有越界。这不足以判定新内核的函数参数、结构体、C++ 虚表和调用约定都兼容。

[原构建的引用汇总](../reports/bringup/prelink.json) · [扩展构建的引用汇总](../reports/bringup/extended-prelink.json) · [版本与依赖检查](../reports/bringup/bundles.json)

## 玄戒 O1 的指针认证

[板级 C 代码](../boards/jinghu/bringup/O80PAuth.c)读取已复制的数值。针对十个核分别检查地址认证、通用认证、16 KiB 页能力、核编号及各阶段一致性。同类核心的能力取最低已知等级。不同认证类别、缺核、重复核、核身份改变、上下文未就绪、开关缺项、唤醒代次过期均会拦截。没有采集认证密钥或改写寄存器。

1. 两个主机系统四套编译器配置完成合成冷启动、上线和两轮唤醒检查。
2. 同一份板级源文件分别生成 Apple arm64e 对象和 LLVM 的 AArch64 指针认证测试 ABI 对象。检查了认证调用、返回及函数指针相关指令。额外核对本项目链接内核含通用认证指令。
3. QEMU 8.2.2 用户态只执行自编 Linux 测试程序。正向组合完成 65,536 次认证回调以及内存交接场景。无相应能力的对照处理器在执行测试调用前以 77 退出。该用户态测试不运行系统组件、XNU 或固件。另有独立的[整机模拟](dual-boot.md)。
4. 板上还需分别证明各核能力、异常级环境、隔离的认证上下文、线程切换和休眠恢复行为。模拟结果不能代替这些证据。

接口依据见 [Clang 指针认证说明](https://clang.llvm.org/docs/PointerAuthentication.html)、[Linux ARM64 能力说明](https://docs.kernel.org/arch/arm64/pointer-authentication.html)及[寄存器字段定义](https://github.com/torvalds/linux/blob/master/arch/arm64/tools/sysreg)。

## 7 Ultra 固件到 XNU

上游 [Mu 286b21be](https://github.com/ayyy7128/Mu-XringO1/commit/286b21be2f79b110718b13fa9cd2d434d8576a6b)新增可选的 jinghu macOS 路径，默认关闭。第二次检查时的[菜单更新](https://github.com/ayyy7128/Mu-XringO1/commit/f78cd0e96519a599ee89d1ab2446c45d2c2d318d)改用当前启动记录识别槽位。应用、加载器及退出顺序的源码检查均通过。内存表、动态上界算法和固件卷描述文件与此前的 d2056215 逐字节相同。上游在说明中标注固件通过实机验证，未提供本工程同一构建、同一系统组件组合的实机记录。

- [菜单到应用](../reports/bringup/route.json)核实了条件打包、两个标识、应用入口、协议版本和加载顺序。发送请求前需要实际可读的卷和有效路径。旧入口路径的 HOB 证据仍缺失。不同路径要分开记录。
- [请求测试](../tests/native/o80_protocol.c)使用固定上游 `RunXnu` 函数与真实协议声明。72 字节请求在主机和 ARM64 COFF 上编译，九个主机案例验证状态、参数、临时对象释放与回调返回。回调刻意返回，不跳往内核。
- [DarwinBoot 对照](../tools/bringup/darwin.py)编译上游解析与布局函数。六套上游测试包含 2,600 个随机内存图，解析器接受本项目内核。原测试的 8 处未对齐读写辅助函数声明在 Linux 上触发 UBSan。只在临时测试副本中将指针参数改为允许未对齐地址的类型，保留原有字节复制、断言与检测。生产源码未改。
- 固件端用 ARM64 COFF 目标，XNU 端用 Apple arm64e 目标分别编译原始头文件。13 个字段的大小和偏移、整体 1,152 字节与 8 字节对齐完全相符。实际链接内核的加载跨度为 23,527,424 字节，入口相对起点偏移 5,555,344 字节。此处只核对 ABI。内核在独立的 QEMU 进程中运行。
- [本板交接实现](../boards/jinghu/bringup/O80Transfer.c)用调用方预留的独立缓冲区解读最后一轮记录。要求已确认来源、设备树归属、加载器占用及 DMA 状态。主机替身模拟取图、提交键和确认退出。失效键最多触发两次重读。每轮重算所有表，拒绝旧键复用、重叠描述符、越界、表满、未知所有权以及不完整的加载首段。错误会清空交接输出。参照 [UEFI 2.11 Boot Services](https://uefi.org/specs/UEFI/2.11/07_Services_Boot_Services.html)。
- [Mu 的 UFS 回调](https://github.com/ayyy7128/Mu-XringO1/blob/286b21be2f79b110718b13fa9cd2d434d8576a6b/Silicon/Xring/O1Pkg/Drivers/O1UfsDxe/O1UfsDxe.c#L990-L1013)把传输未结束视为异常。原厂状态是否确实恢复、USB 退出后的键鼠重枚举、GOP 画面能否保持，都需要同轮设备证据。

### 16 GB 与 12 GB 的内存和功耗

[双规格测试](efficiency.md)另有 1,152 轮、2,304 张合成内存图。若新增的 4 GiB 均位于无法使用的高区，候选量不变。若全部进入连续主区，最宽松的合成情景含首段 13.290 GiB，扣首段后 13.084 GiB。没有用零售标签推定实际分布。

### 12 GB 回归基线的容量

[实际内核布局与合成内存图](../reports/bringup/matrix.json)共 384 轮、768 张图。两套主机 C 编译器和独立 Python 计算对照，逐字节核实内存表投影。最宽松情景只有内核、引导参数和假设为 32 KiB 的树，没有实际系统载荷。此情景假设四段 Bank0 均得到许可，Bank2 即使标成普通内存仍不进入交接。

| 情景 | 字节 | GB | GiB |
|---|---:|---:|---:|
| 原有 16 KiB 静态上限 | 9,994,420,224 | 9.994 | 9.308 |
| 按链接偏移和窗口粒度筛选后，含加载首段 | 9,975,562,240 | 9.976 | 9.290 |
| 上一行再扣除加载首段 | 9,821,208,576 | 9.821 | 9.147 |
| 不计 Bank0，仍含加载首段 | 8,369,733,632 | 8.370 | 7.795 |

在第二行，加载起点低侧保留 16,793,600 字节，窗口上方另有 2,064,384 字节未计入。若固定 10 GiB 为参照，还差 726.5625 MiB。四段低地址共 1,605,828,608 字节，已经计入。147.203125 MiB 的加载首段包含内核、参数和早期预留。仅扣首段还不能得到运行期空闲量。动态池、设备访问能力、XNU 管理页数和长期稳定性仍无实测。

## 供电方向对照

[WoA 53150394](https://github.com/ayyy7128/O1-WoA-Drivers/blob/53150394898eae71ee6b1f9ccfbd0fa515a479e2/drivers/battery/o1batt_core.h#L899)指出，平板向 OTG 外设或无源 DP 转接线供电时也能读到约 5 V。新检查仅对照该状态判断函数。在 16,384 组输入中，C 参考函数和独立实现给出相同答案。高压快充的 7S Pro 专用改动不能用作 O80 已兼容的证据。

[同次连接核对](../tools/bringup/direction.py)绑定完整 PD 记录的文件摘要、事件序号、协商代次、时间区间和交换记录摘要。供电角色、硬件反向指示和 USB 表流向分别核对。发现反向供电或矛盾后，本代和后续记录不再计入输入候选。信息不足不推断成功。DP 模式本身不决定供电方向，参考 [Linux Type-C 接口](https://docs.kernel.org/driver-api/usb/typec.html)。

[合成结果](../reports/bringup/direction.json)覆盖普通输入、带供电的显示连接、反向供电、角色变化、缺字段和功率表出口方向。样本中的瞬时输入与电池净充电分别判定。真实华为 HW-200500C02 的固定 PD、PPS 及持续输入均未知。程序不连接控制器或设置电压电流。

## 复查方法

在干净副本的工程根目录，可用 Python 3.11 及以上版本复核公开证据。第二条预期返回 2，表示尚未具备原生启动证据。公开仓库不包含 Apple 系统组件。

```sh
python -B -m tools.bringup.evidence
python -B -m tools.bringup.evidence --require-boot
python -B -m tools.bringup.direction --check
python -B -X utf8 tools/check_public.py --test
```

在按[原构建说明](xnu-host.md)准备好的普通用户 Linux 环境中，保留原始基线，另用两个新目录。扩展链接本身不需要 Apple 恢复包。

```sh
LAB="$HOME/jinghu-host-26C62"
WORK="$HOME/jinghu-integration"
python3 -B tools/bringup/kernel_build.py --lab "$LAB" --name o80-first
python3 -B tools/bringup/kernel_build.py --lab "$LAB" --name o80-second
```

完整主机回放还使用以下输入。

1. 按[独立锁文件](../tools/bringup/sources.lock.json)准备 `$WORK/src/darwin` 和 `$WORK/src/prelink` 两棵只读源码树。使用 `$LAB/src/UniXNU` 对应的版本。Mu basecore 头文件来自[原始 UEFI 来源清单](../reports/uefi-units/sources.json)。
2. Mu 早期与新增版本分别放在 `refs/ayyy7128/Mu-XringO1/<提交>/`。清单中 11 份文本按 SHA-256 核查。后续菜单及旧版对照文件由[顺序检查器](../tools/bringup/route.py)锁定。单份 WoA 电池头文件的相对路径、提交和摘要见[对照结果](../reports/bringup/direction.json)，位置为 `refs/ayyy7128/O1-WoA-Drivers/<提交>/` 下的对应路径。
3. 本轮使用 Ubuntu 24.04 的 Clang 18、GCC、LLD、libubsan、QEMU user 8.2.2 和项目自建 Clang 24。将 Ubuntu 的 qemu-user、libcapstone4、liburing2 在工程专用 `$WORK/deps` 下按包目录结构解包。另有单独的 QEMU 系统测试，不需要在电脑上注册任何模拟器服务。
4. 在 Windows 上复测十三个扩展模块可运行 `python -B -m tools.bringup.windows --compare`。沿用本项目已有的 MSVC 和已校验便携 Zig，不替换系统编译器。
5. Linux 完整回放还读取 `refs/MiCode/Xiaomi_Kernel_OpenSource/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/soc/O1_cpu.dtsi`。按[时间表核对器](../tools/bringup/efficiency.py)的摘要和[频点核对器](../tools/bringup/demand.py)的筛选规则验证以后才运行。

6. 在 `$WORK/kernel-probe/extracted` 下保留 Ubuntu 24.04 的 qemu-system-arm、qemu-efi-aarch64、libpmem1、libnuma1、librdmacm1t64、libibverbs1、libslirp0、libaio1t64、libnl-3-200、libnl-route-3-200、libdaxctl1、libndctl6 的解包结构。模拟器为 8.2.2，测试固件为 2024.02-2ubuntu0.10。二者摘要保存在[虚拟执行记录](../reports/bringup/firstboot.json)。虚拟机只挂载 RAM 中用于检查的临时只读介质。未向模拟器提供 Apple 恢复包、设备固件或实体存储。
7. [增补来源清单](../tools/bringup/o80.lock.json)锁定了 17 份板级源码，路径为 `refs/<仓库>/<提交>/<文件>`。独立检查命令为 `python -B -m tools.bringup.board_sources`。

```sh
python3 -B -m tools.bringup.host --lab "$LAB" --work "$WORK" --name o80-first --repeat o80-second
```

如持有获准本地使用且版本精确匹配的文件，另可传入 `--members`、`--cache` 与 `--baseline` 三个本地路径，分别指向七个原始文件所在目录、未经修改的解压后文件和 24 模块旧内核。恢复包成员只挂给离线核验进程。没有这些文件时，主机回放仍可进行，组件对照仅能检查已发布的统计记录。板级源码变化后可在两次独立构建并提供全部合法输入的条件下使用 `--stage-records`。输出留在 `build/bringup/review-<构建名>`，仅供人工复核，不自动更新发布记录。

[本地输入程序](../tools/bringup/local_inputs.py)读取指定的已选文件，或从已持有的完整同版 ZIP64 中读取固定条目。只接受本工程核对过的 LZFSE 解码器。输入应包括两份原名 plist 和五份以清单键命名的 IM4P，文件名中逗号换成短横线。输出到受忽略的 `build/bringup/local-26C62`，已有输出时拒绝覆盖。本轮验证使用了分段读取后的七份成员，未下载完整约 26 GB 的恢复包。完整本地 ZIP 入口只验证了合成 ZIP 的读取和拒绝条件。

[更新分支记录](../reports/bringup/heads.json)保留 9 个 P0 和另两个关联分支在核对时的提交。初始锁不变。此次没有切换正式版本、获取任何密钥或尝试操作零售设备。
