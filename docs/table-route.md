# O80 的标准设备树表入口

[交接顺序](entry-source.md) · [原入口检查](hob-review.md) · [新入口 C 代码](../drivers/handoff/JinghuHob.c) · [合成结果](../reports/table-route/offline.md) · [双编译器结果](../reports/table-route/native.md)

**当前上游不能直接通过此项核对。** [O1FdtDxe.c](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Silicon/Xring/O1Pkg/Drivers/O1FdtDxe/O1FdtDxe.c#L35-L49) 将副本存入 EfiBootServicesData，类型为 4。[UEFI 2.11 的设备树表条款](https://uefi.org/sites/default/files/resources/UEFI_Spec_Final_2.11.pdf#page=184)要求 EfiACPIReclaimMemory，类型为 9。类型差异会使系统在退出启动服务后难以判断副本的保留期。未改变 O80 固件，未把类型 4 改写成 9，不能凭这份源码判断量产设备的实际启动路径。

[UniXNURamDiskDxe.c](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/package/UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.c#L324-L354) 先找入口参数 GUID HOB。没有找到时可能直接返回成功，未必发布任何只读块设备。启动介质是否发布须有独立证据。

## 两条独立入口

- `jh_hob_review` 始终要求与原始交接一致的入口参数 HOB，并核对标准表副本。只看到标准表会拒绝。
- `jh_table_review` 是本地独立实现。仅对合成、明确观察到同一轮入口参数 HOB 为空的情况，直接读取提供给它的标准表片段。原始记录中 HOB 项有冲突或未确认来源时不能使用。两条入口不会自动切换，也没有生成 HOB、挂载介质、发布块设备或调用固件服务的功能。
- [UEFI 类型测试](../tests/native/uefi_video.c)通过 Mu 的 FDT_TABLE_GUID、EFI_CONFIGURATION_TABLE、EFI_MEMORY_DESCRIPTOR 和 HOB 定义验证布局。配置表每项 24 字节，前 16 字节按 EFI GUID 字节序解释。地址字段只作为脱敏后的整数比较，任何序列化地址均不会用于取数。
- 本地检查限定安装、读取和最终交接三个时点。三次均须匹配同一轮、同一副本和完整的内存描述符覆盖。重名项、其他标识指向副本内、后续改为普通内存、运行时属性、覆盖空洞、截断及算术溢出均拒绝。检查器对描述符另采用升序、零虚拟地址、仅写回缓存属性的保守子集。这些是工程限制，不代表 UEFI 对所有表都如此要求。
- 三份树副本逐字节一致后，检查 /chosen 的未压缩范围和尾端填充。非扇区整数倍时，需独立验证补齐到 512 字节后的全部尾部，不读取任何载荷。完整树结构、占用与其他来源仍由上层先独立验证。

## 单独核对副本的保留方式

[本地实现](../tests/native/uefi_fdt_policy.c)和[对照工具](../tools/fdt_policy.py)在自有缓冲区内完成。先检查固定的源码摘要与分配语句，再用 Mu 头文件提供的页面宏及内存类型做两套独立假设。先在主机解析完整合成树，C 入口再查长度、大端头部、缓冲区容量和别名，复制到整页缓冲并清零页尾。没有调用分配或发布服务。页尾清零是本地处理，未假定上游会执行。程序不接收设备记录。

| 对照 | 观察结果 | 仍缺少的证据 |
|---|---|---|
| 从类型 4 开始创建 | 72 组均因保留类型拒绝 | 设备实际固件和内存表 |
| 从类型 9 开始创建 | 72 组均通过本地标准表路径 | 运行中的提供者、读取者和交接时序 |
| 只把安装、查找、最后交接中的某次改为 4 或 7 | 432 个合成反例均拒绝 | 不能以单个时点代替整轮 |
| 两类样例交给原入口 | 缺少入口参数记录，144 组均拒绝 | 入口参数 HOB 及只读介质确实发布的独立记录 |

[实编复算](../reports/table-route/policy-native.md)覆盖 1、2、5 页的树，两种地址宽度，511、512、513 字节的载荷长度，以及 40、48、64、4096 字节的描述符步长。在副本两端各放 2 MiB 相邻普通页，分别让副本位于主窗口内及下方。共 864 次用 DarwinBoot 的实际窗口函数复核。主窗口内留出精确的副本空洞，窗外保留两段，按 64 KiB 边界向内收缩。没有合并跨过副本，两种保留方式均没有增加可用字节。

[现有快照导入器](../tools/jinghu_fdt.py)仍按已锁定的提供端核对类型 4。这个判定只说明来源阶段吻合。它不会使类型 4 通过标准表路径，也不会把收到的类型 9 当成已锁定的固件记录。变更固件版本时必须独立匹配新来源。没有改动实机快照、板级默认配置或参考树。

## 主机复算

```powershell
python -B -X utf8 tools/table_route.py
python -B -X utf8 -m unittest discover -s tests -p test_table_route.py
python -B -X utf8 tools/fdt_policy.py
python -B -X utf8 -m unittest discover -s tests -p test_fdt_policy.py
python -B -X utf8 tools/table_route_native.py
python -B -X utf8 tools/fdt_policy.py --native
```

最后两项使用总测生成的两套 x64 动态库与 UEFI 对照库。以合成字节进行检查，类型 4 反例必须拒绝。通过只表示该组输入在离线检查范围内一致。对照库和 O80 静态库没有链接成 UEFI 驱动或目标系统。
