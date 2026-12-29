# O80 实时设备树与 EFI 内存表的离线复核

状态为 **host-verified**，数据全部合成。只处理已经脱敏的独立文件。没有读取机器或平板上的物理地址，没有访问启动服务。

从工程根目录运行下列命令。前 3 条只依赖 Python 标准库。最后一条单独编译本机 x64 测试程序，需要指定版本的 MSVC 和本地 libfdt 源文件。

```powershell
python fixtures/fdt/make_fixture.py
python tools/jinghu_fdt.py --meta fixtures/fdt/synthetic.json --dtb fixtures/fdt/synthetic.dtb --efi fixtures/fdt/synthetic.efi.bin --out reports/fdt
python -m unittest discover -s tests -p "test_fdt*.py" -v
python tools/fdt_oracle.py
```

原始二进制不进版本管理，可由生成器重建。导入器的入口为 `tools.jinghu_fdt.to_snapshot(dtb, efi, meta)`。两个二进制参数为 bytes，第三个参数为字典。解析失败抛出 `SnapshotError`，命令行以 2 退出并用 blocked 结果覆盖本次输出目录里的旧报告。成功时的 `snapshot.json` 可直接交给 `jinghu_memory.py`。最终页级计算见同目录的 `summary.json` 和 `summary.md`。

## 数据边界

- 仅接收已完成叠加的单棵大端 DTB v17。解析结构块、字符串块和保留表，检查终止符、边界、重复属性、深度与记录数。按每级父总线的 1 或 2 个地址与大小单元解析多组 reg。空 ranges 表达恒等映射，非空映射须能唯一覆盖完整区间。缺失转换、跨窗口、溢出或不支持的单元数均阻断。大小单元数为零的普通总线子节点仅表示设备标识。chosen 的隐式地址空间取根节点。
- 元数据示例为 [synthetic.json](../fixtures/fdt/synthetic.json)。板名、机型、来源类别、固件、同次记录代号和两个 SHA-256 值必须逐项一致。来源代号只用脱敏短标签。摘要只检查文件对应关系，无法证明来源可信。不要把真实序列号、账户、启动参数或随机种子交给脚本。将来经授权的脱敏输入及其输出需放在私有忽略目录中。原始 DTB 与 EFI 表的物理位置由各自 start 描述，保留完整长度。live 记录额外仍被占用的物理区间，必须另行核实清单完整性。
- `bank_by_reg` 逐节点、逐元组描述 Bank 归属，禁止按地址高低填入。缺标签被拒绝，显式 unknown 会保留扣除理由。Bank2 即使落在 EFI 普通内存中仍由主审计器整段隔离。静态表、同次固件归属与地址别名仍需另证。
- EFI 描述符数组不含数量前缀。需要显式版本 1、步长和字节序。每个描述符的页数均按 4096 B 解释。目标 ARM64 只接收小端，合成样例还可指定大端测试。重复记录去重，矛盾重叠拒绝。仅将具有 WB 能力且没有受限或未知属性的 ConventionalMemory 交给下游。运行时、加载器、启动服务、ACPI、MMIO、未接受及未知类型全部排除。将运行时属性误附于普通内存也会排除。
- 保留表、所有静态 reserved-memory 区间、no-map、reusable、CMA、DMA、TEE、固件、帧缓冲、初始 RAM 盘、其他可解析物理设备 reg 均保持排除。usable-memory 只缩小授权区域。memory-region 必须指向有效保留节点。EFI 表地址、字节数、版本和步长与 chosen 属性存在时须一致。
- size 与 alloc-ranges 描述分配需求和许可范围。活跃动态池必须在 `dynamic` 中提供同次实际放置记录，按节点全路径索引，核对固件、来源、记录代号、长度、对齐、窗口、声明 RAM 包含性以及动态池间重叠。只有禁用且无人引用的动态请求可省略。未解析即阻断，绝不按请求长度虚构一个基址。

## 板级依据与局限

| 资料 | 读取的内容 | 在本模块中的用途 |
|---|---|---|
| [Mu-XringO1 4dccb88](https://github.com/ayyy7128/Mu-XringO1/blob/4dccb88119fe24788c847506da57f095996b7e79/Silicon/Xring/O1Pkg/Drivers/O1FdtDxe/O1FdtDxe.c#L14-L49) | O1FdtDxeInitialize 发布配置表副本 | capture 限定该阶段，副本需页对齐、最多 2 MiB 并完全落入 EfiBootServicesData。其他固件路径须另核实 |
| [jinghu-linux 592599b](https://github.com/ayyy7128/jinghu-linux/blob/592599bcb171bcc1840cb4dfe0aa0816c29fdad2/uefi/O1LinuxBoot/O1LinuxBoot.c#L414-L480) | 配置表副本后续可能变更 chosen、initrd 及 simple-framebuffer | 合成数据覆盖这些字段，启动器未改写前不能推定它们已存在。GOP 缓冲须另用 live 补齐 |
| [MiCode 0b42621 的 O80 描述](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad.dtsi#L9-L13) | 板名及 compatible、根 cells | capture 要求板名与兼容字符串一致，合成标识不能直接切换成 capture |
| [MiCode 同提交的保留区](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/soc/O1_reserved_memory.dtsi#L141-L225) | Wi-Fi、图形及受保护堆等动态池 | 可分配窗口上界不构成 Bank2 授权，必须核实设备叠加后的最终状态 |
| [一加 v0.15.0 对照](https://github.com/yzddmr6/onepluspad-2pro-macos/blob/c5dee36fa8637bc6b558168fc0609f5ae8750547/tools/erhai-memory.py) | 启动侧与主机侧交叉检查的思路 | O80 独立实现，不使用一加的特定地址、DDR 授权来源、XNU 窗口或驱动代码 |

## 可复核结果

微型夹具只描述 4 MiB 离散 RAM，12 GiB 是目标 SKU 声明。输入在 4 KiB 计数下保留低区 244 页和高区 505 页，合计 3,067,904 B。按 16 KiB 向内对齐后合计 3,047,424 B。Bank2 均计 0。此测试数值不可用于估算目标机容量。XNU 接管与运行期空闲均为 null。

标准库测试覆盖逐字节截断、600 组固定种子字节变化、500 组逐字节可用区对照、EFI 属性和字节序、动态池、跨来源冲突及旧成功报告替换。独立 dtc 命令在此机未找到，该可选测试跳过。

[libfdt 交叉验证](../reports/fdt/libfdt.json) 使用 [dgibson/dtc 81891f1](https://github.com/dgibson/dtc/tree/81891f1efd3abd9b2eeba0d3ad6afc4424767351/libfdt) 的 BSD-2-Clause 选项。读取并核对 SHA-256 后单独编译 fdt.c、fdt_ro.c、fdt_check.c 与 [测试入口](../tests/native/fdt_oracle.c)，不执行第三方脚本，源码未修改。自写入口使用 MSVC C11 /W4 /WX。外部只读单元保留 5 次 C4244 和 17 次 C4267 窄化警告，位置在 JSON 中。测试程序只接收不超过 2 MiB、有合成标志的样例，所有偏移、长度和指针差均在该界限内。本机 25 例正向与 4 例损坏输入结果一致，累计核对 624 个节点、2347 条属性和 67 项保留记录。交叉验证范围限于结构、路径、层级、保留表、属性名与原始值。EFI 归属和 XNU 接管能力仍需分别验证。
