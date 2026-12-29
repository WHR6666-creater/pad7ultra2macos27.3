# O80 动态内存与交接边界

本次复核面向小米 Pad 7 Ultra 12 GB + 512 GB，目标为 macOS 27.3 26C62。所有读写都在电脑上的工程目录内完成。三个公开资料重建样本均无法通过交接检查。实际 XNU 接管量、运行期空闲量仍未知，新增获准内存为 0 B。

## 12 GiB 情景的边界

[新版 Mu 的设备内存表](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Platforms/Xiaomi/jinghuPkg/Library/MemoryMapLib/MemoryMapLib.c)与旧锁 4dccb88119fe 的 26 行静态描述符逐项相同。新代码在返回内存表前按检测结果改写 System RAM Main 的长度。[检测函数](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Silicon/Xring/O1Pkg/Include/O1DynamicRam.h#L308-L336)在 Bank1 原始末端留出 8 KiB，然后取主区内最早的有效固定保留起点与该末端的较小者，向下对齐到 4 KiB。它只给出一段连续主区的上界。缓存交接记录和默认回退也能产生相同的上界，单凭数字或 ODYNRAM1 标记不能证明本次启动读取了真实设备树。

下表为合成场景。沿用旧源码上限、扣掉 DXE 堆、对所有 Bank 强制应用 EFI 权限及保留项，按完整目标页计数。为检查上限，基准场景故意把三个 Bank 全标为普通 EFI 内存，不放入未定址动态请求。表中容量均在内核开销之前。

| 场景 | 页长 | Bank0 B | Bank1 B | Bank2 B | 合计 GiB | 距 10 GiB 差 MiB | 距 11 GiB 差 MiB |
|---|---:|---:|---:|---:|---:|---:|---:|
| 仅尾部保护 | 4 KiB | 1,605,828,608 | 8,388,599,808 | 0 | 9.30803680 | 708.5703125 | 1,732.5703125 |
| 仅尾部保护 | 16 KiB | 1,605,828,608 | 8,388,591,616 | 0 | 9.30802917 | 708.578125 | 1,732.578125 |
| 尾前 512 MiB 有 16 MiB 固定保留 | 4 或 16 KiB | 1,605,828,608 | 7,851,737,088 | 0 | 8.80804443 | 1,220.5625 | 2,244.5625 |

第三种场景中，按 4 KiB 仅扣保留洞会比连续截断多算 520,085,504 B，约 495.992 MiB。固件已缩短主描述符，洞后的空间不能凭算术重新加入。FDT 保留表、已定位的 DMA 和 EFI 运行期内存则需在截断之外另扣。输出还单列最大连续段及旧 DarwinBoot 窗口模型的结果。后者沿用 tools/window.py 的 128 MiB 合成载荷和零偏移，不能作为内核实测数据。

## 与 O80 公开摘要复核

[外部项目](https://github.com/yanghoalin/UniXNU-jinghu/tree/8fd49e15ecb4f781c9b8ce299a19310d1e54d314)的 [Android 记录](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/target.toml)报告 MemTotal 11,837,944 KiB，约 11.28954 GiB，页长为 4 KiB。该项目未核对运行时内存表。[示例配置](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/board.toml)仍标为 example，系统配置为 26C5035r。

依据 [OS4.0.6.0 静态字段](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/fixtures/o80.json)及[公开样本说明](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/docs/inspection.md#L55-L68)在内存中重建了三份有界合成 FDT，包含 26 条固定区间和 10 条未定址请求。没有原始实机 DTB 或匹配的 EFI 表。下表的末端均不包含在主区内。

| 输入形状 | Mu 解析的 Bank1 上界 | 3.5 GiB 示例中落到上界之外的量 | 本地拒绝原因 |
|---|---|---:|---|
| 静态 3 + 4 + 1 GiB | `0x1ffffe000` | 0 | 与 12 GiB 目标几何不符 |
| 合成 3 + 8 + 1 GiB | `0x2ffffe000` | 0 | 动态请求缺少同次分配位置 |
| 同上，样本中加入一处 2 MiB 保留 | `0x1e8000000` | 128 MiB | 动态请求缺少同次分配位置 |

3.5 GiB 是外部示例的总窗口，内核自有窗口为 3 GiB。10 项请求的范围、大小和对齐要求与旧 MiCode 源码逐项相同，合计 811 MiB，其中 6 项的允许范围与样本相交，合计 656 MiB。允许范围不确定最终落点，不能把 656 MiB 当作实际占用或直接相减。外部摘要的 compatible 为 `XiaoMi,Xring_o1-o80-pad`，旧采集校验要求 `XiaoMi,Franklin1-o80-pad`。真实采集白名单保持原样。

### 12 GiB 容量守恒

用 [MiCode O1_basic.dts](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/soc/O1_basic.dts#L68-L75) 的实际 reg 单元重算，三段静态范围与 OS4 摘要相同。[O80 内存覆盖文件](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_memory.dtsi)没有改写范围。下表按 GiB 给出半开区间。

| 来源 | Bank0 | Bank1 | Bank2 | 声明合计 |
|---|---|---|---|---:|
| MiCode 基础设备树与 OS4 静态摘要 | [0, 3) | [4, 8) | [32, 33) | 8 GiB |
| Mu 的 12 GiB 注释与本地合成几何 | [0, 3) | [4, 12) | [32, 33) | 12 GiB |

两种几何的差额来自 Bank1，Bank2 的 1 GiB 均已计入。12 GiB 形状下，低位两段合计 11 GiB。地址范围 [3, 4) 和 [12, 32) 未声明为 RAM，合计 21 GiB，不能从地址最高端 33 GiB 推断安装量。所查源码没有给出把这些区域当作隐藏内存、Bank2 别名或经控制器重映射后的额外内存的依据。也没有同次实机采集来证明实际地址解码。

[Mu 的 SMBIOS 更新函数](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Platforms/Xiaomi/jinghuPkg/Library/SmBiosTableLib/SmBiosTableLib.c#L20-L36)将总量用于 Type16、17 和 19。以 12 GiB 代入 Type19 的 KiB 闭区间公式，转换成半开地址为 [4, 16) GiB。与上表相比，它多覆盖了 [12, 16) 的 4 GiB，又未覆盖 Bank0 和 Bank2 共 4 GiB。这个汇总字段不参与内存授权。新增守恒测试在本地规范化输入上把低位两段扩成 12 GiB 后再算高位 1 GiB，Python 容量检查、既有区间审计和独立 C 校验均拒绝该 13 GiB 情景。

### Bank0 和 Bank2

- Bank0 已计入四段，共 1,531.4375 MiB。对照两套静态资料的物理区间，26 项中 24 项一致。DPU logo 整体后移 66 MiB，前后均在 Mu 的显示保留区内。XHEE 从 88 MiB 改为 64 MiB，差出的 24 MiB 落在 Mu 已许可区间之外，未获释放证明。
- 用极端假设检验 10 GiB 目标。即使把旧 Bank0 未归类的 554.98828125 MiB、上面的 24 MiB 和 128 MiB DXE 堆都额外算入，并假定没有其他开销，在不用 Bank2 的情况下，4 KiB 和 16 KiB 分别仍差 1.58203125 和 1.609375 MiB。这只衡量列出的三项假设，不能推出其他保留区能否回收。
- Bank2 仍无普通内存描述符。注释边界之前的 86.28125 MiB 同样没有所有权凭据。即便合成 EFI 允许整个 Bank2，独立 C 扫描及 Python 审核都给出 0 B。

## 复算

在工程根目录执行。前两条只需工程内的旧静态抽取报告与 Python 文件，无需 refs。第三条还要求本地旧源码锁、reports/refresh-20261229 中对应的新锁、已缓存源码及 MSVC x64。

```powershell
python -B -X utf8 tools/mu_dynamic.py
python -B -X utf8 -m unittest discover -s tests -p 'test_mu_dynamic*.py' -v
python -B -X utf8 tools/mu_dynamic_native.py
```

- [合成场景及逐段结果](../reports/memory/dynamic/summary.json)含 12 个命名场景及两种页长。16 个 Python 测试覆盖交接来源、字段一致性、动态请求、EFI 属性和页边界。
- [MSVC 及公开资料复核](../reports/memory/dynamic/native.json)记录 Git blob 与 SHA-256 核验后的结果。12 个命名场景加 128 个固定种子的合法随机场景，共 280 组页长与逐段比较。另有 3 个公开摘要重建样本和 13 个独立交接拒绝条件。
- [独立 C 校验](../drivers/handoff/JinghuDynamic.c)只收调用方提供的数值、已复制的 32 字节记录及证据状态，返回主区上界。调用方负责核实来源、所有权和同次采集。失败输出清零。主机脚本再调用既有区间扫描代码核对每段。测试用的交接记录由合成数据构造，不提供实机来源保证。
- [主机对照入口](../tools/mu_dynamic_native.py)在本地 build 目录内临时提取 Mu 只读解析函数及四个辅助函数。包含物理地址访问的后续函数未进入编译。仅接收程序生成的有界合法结构，未执行固件、物理地址访问、引导或刷写。
