# O80 入口参数、FDT 配置表和 RamDisk 的源码核对

**找到了 O1 的 FDT 交接记录写入者，仍未确认 UniXNU 所需入口参数 HOB 的生产者。** 二者的用途和查找方式不同。即使日志中同时出现 O1 安装 FDT 表成功和 RamDisk 入口返回 EFI_SUCCESS，也不能据此确认只读块设备已发布。

[逐项证据](../reports/entry-source/sources.json)列出 36 份锁定文本的路径、提交、Git 对象、SHA-256 和关键行。该检查不读取实机、二进制或启动日志，不运行任何上游脚本，不跟随配置引入的其他文件。

## 哪些版本可关联

|来源|有直接依据的关系|仍需补证|
|---|---|---|
|Mu-XringO1 `d2056215`|[jinghu.dsc](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Platforms/Xiaomi/jinghuPkg/jinghu.dsc#L7-L18) 指定本板 FDF 并引入 [O1Pkg.dsc.inc](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Silicon/Xring/O1Pkg/O1Pkg.dsc.inc#L7-L12)，后者按包名引用 SiliciumPkg。|此提交未提供选择下列 Silicium 修订版的 Git 子模块指针。包名相同不能确定底树版本。|
|Mu-Silicium `afbb34fc`|[子模块声明](https://github.com/Project-Silicium/Mu-Silicium/blob/afbb34fc538b63ded6b767e644f800c55313e854/.gitmodules)与锁定目录树中 Mu_Basecore 的 Git 指针共同指向 microsoft/mu_basecore `e6a6ed8c`。|两者只作可复核的对照组合，无法据此判断 O80 实际采用的编译选项、补丁和库替换。|
|UniXNU `71222d64`|[UniXNUPkg.dsc](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/package/UniXNUPkg/UniXNUPkg.dsc#L22-L56) 选择同路径的 DxeHobLib 并列出 UniXNURamDiskDxe。|该包选择了哪个版本的 MdePkg、怎样装入 O80 的最终固件仍未知。也未证明这是 26C62 实际采用的驱动集合。|

[jinghu.fdf](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Platforms/Xiaomi/jinghuPkg/jinghu.fdf#L16-L73)的紧凑固件卷列有 SEC 和主固件卷，主卷引用的 [DXE.inc](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Platforms/Xiaomi/jinghuPkg/Include/DXE.inc#L26) 与 [板级组件表](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Platforms/Xiaomi/jinghuPkg/jinghu.dsc#L54-L69)均列出 O1FdtDxe。检查过的这几份板级清单没有显式列出 UniXNURamDiskDxe，独立加载、图像合并或其他集成方式仍有待证实。[O1 驱动](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Silicon/Xring/O1Pkg/Drivers/O1FdtDxe/O1FdtDxe.inf#L1-L29)与 [RamDisk 驱动](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/package/UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.inf#L1-L31)的依赖表达式均为 TRUE，不能根据文件列举顺序推定两驱动实际派发次序。

## 记录在什么阶段产生和消费

下列顺序按函数调用关系整理。第 2 至 4 步以对照底树、相应库选择和成功分支为前提。

1. [O1 BootShim](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/BootShim/BootShim.S#L24-L39) 保存传入的 x0，另写入 O1FDT001 标识并清除独立的动态内存缓存标识。工具只比较源码中的标识、位置和字段偏移，确认两处 O1 消费者读的是同一套声明。此时尚未证明 x0 来自何处、指针有效或该入口确实运行。
2. 对照 [SEC 汇编入口](https://github.com/Project-Silicium/Mu-Silicium/blob/afbb34fc538b63ded6b767e644f800c55313e854/Silicon/Silicium/SiliciumPkg/Sec/AArch64/ModuleEntryPoint.S#L15-L60)先调用平台汇编初始化。[默认汇编钩子](https://github.com/Project-Silicium/Mu-Silicium/blob/afbb34fc538b63ded6b767e644f800c55313e854/Silicon/Silicium/SiliciumNullPkg/Library/PlatformSecLibNull/AArch64/PlatformHelperNull.S#L8-L9)直接返回。后续指令复用 x0，C 入口为 [SecEntry(VOID)](https://github.com/Project-Silicium/Mu-Silicium/blob/afbb34fc538b63ded6b767e644f800c55313e854/Silicon/Silicium/SiliciumPkg/Sec/Sec.c#L151-L174)，再调用 SecMain。没有从这些语句识别出向目标 GUID HOB 保存原 x0 的动作。
3. [默认库选择](https://github.com/Project-Silicium/Mu-Silicium/blob/afbb34fc538b63ded6b767e644f800c55313e854/Silicon/Silicium/SiliciumPkg/SiliciumPkg.dsc.inc#L176-L197)下，[PlatformInitialize](https://github.com/Project-Silicium/Mu-Silicium/blob/afbb34fc538b63ded6b767e644f800c55313e854/Silicon/Silicium/SiliciumNullPkg/Library/PlatformSecLibNull/PlatformSecNull.c#L9-L12)直接返回。[SecMain](https://github.com/Project-Silicium/Mu-Silicium/blob/afbb34fc538b63ded6b767e644f800c55313e854/Silicon/Silicium/SiliciumPkg/Sec/Sec.c#L93-L145)在未定义 MDEPKG_NDEBUG 时可能先通过固件版本输出查询显示保留区。随后 [InitializeMemory](https://github.com/Project-Silicium/Mu-Silicium/blob/afbb34fc538b63ded6b767e644f800c55313e854/Silicon/Silicium/SiliciumPkg/Sec/Sec.c#L55-L88) 查询 DXE Heap，[查表函数](https://github.com/Project-Silicium/Mu-Silicium/blob/afbb34fc538b63ded6b767e644f800c55313e854/Silicon/Silicium/SiliciumPkg/Library/MemoryMapHelperLib/MemoryMapHelper.c#L5-L23)已调用[板级 GetMemoryMap](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Platforms/Xiaomi/jinghuPkg/Library/MemoryMapLib/MemoryMapLib.c#L58-L69)。这一步早于构造 HOB 列表。[动态内存读取逻辑](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Silicon/Xring/O1Pkg/Include/O1DynamicRam.h#L336-L380)先查缓存，否则尝试读取 O1 交接记录。读取失效时可保留并缓存默认值。缓存有效不能单独证明采用了真实内存图。
4. 之后才构造并保存 HOB 列表。[MemoryPeim](https://github.com/Project-Silicium/Mu-Silicium/blob/afbb34fc538b63ded6b767e644f800c55313e854/Silicon/Silicium/SiliciumPkg/Library/MemoryInitPeiLib/MemoryInitPei.c#L86-L154) 再读内存图，按条件产生资源描述、内存分配和内存类型信息 HOB。完成栈和 CPU HOB 后，[默认 PlatformPeim](https://github.com/Project-Silicium/Mu-Silicium/blob/afbb34fc538b63ded6b767e644f800c55313e854/Silicon/Silicium/SiliciumNullPkg/Library/PlatformPeiLibNull/PlatformPeiNull.c#L13-L19)显式构造固件卷 HOB。成功路径接着运行库构造函数、解压固件卷、加载 DXE 核心。普通 HOB 的出现无法证明另有入口参数 HOB。
5. [O1FdtDxe](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Silicon/Xring/O1Pkg/Drivers/O1FdtDxe/O1FdtDxe.c#L14-L50)检查 O1 标识、指针、FDT 头和长度，申请 EfiBootServicesData 并复制 FDT，再尝试通过 gFdtTableGuid 注册副本。这里未找到直接写入目标 GUID HOB 的调用。该副本与 RamDisk 可能读取的另一地址也没有同轮一致性证明。

## 三个标识对应三种查找

|对象|公开标识|源码中的职责|
|---|---|---|
|[FDT 配置表](https://github.com/microsoft/mu_basecore/blob/e6a6ed8c952a8562f220365c5a45259b2b105657/MdePkg/Include/Guid/Fdt.h#L11-L14)|`b1b621d5-f19c-41a5-830b-d9152c69aae0`|O1FdtDxe 用它注册 FDT 副本。|
|[HOB 列表配置表](https://github.com/microsoft/mu_basecore/blob/e6a6ed8c952a8562f220365c5a45259b2b105657/MdePkg/Include/Guid/HobList.h#L20-L25)|`7739f24c-93d7-11d4-9a3a-0090273fc14d`|对照 [DxeHobLib](https://github.com/microsoft/mu_basecore/blob/e6a6ed8c952a8562f220365c5a45259b2b105657/MdePkg/Library/DxeHobLib/HobLib.c#L40-L52) 在缓存为空时按该标识取得早期交接记录列表。|
|[入口参数 GUID HOB](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/package/UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.c#L19-L22)|`daee82e6-8090-4e72-bfb9-78c13cd4e359`|RamDisk 请求列表中第一个指定类型且名称匹配的条目，并从其数据区读取 64 位 FDT 指针。|

[对照库的查找顺序](https://github.com/microsoft/mu_basecore/blob/e6a6ed8c952a8562f220365c5a45259b2b105657/MdePkg/Library/DxeHobLib/HobLib.c#L199-L245)为先取列表，再在 GUID 扩展类型中比较名称。[PI 结构](https://github.com/microsoft/mu_basecore/blob/e6a6ed8c952a8562f220365c5a45259b2b105657/MdePkg/Include/Pi/PiHob.h#L410-L422)和[数据区宏](https://github.com/microsoft/mu_basecore/blob/e6a6ed8c952a8562f220365c5a45259b2b105657/MdePkg/Include/Library/HobLib.h#L635-L655)给出 24 字节 GUID HOB 头。对格式正确的记录，至少再有 8 字节有效数据才满足该消费者的长度条件。32 字节只表示最小结构长度，不代表完整列表有效。对照库的 [DXE 阶段两个构造接口](https://github.com/microsoft/mu_basecore/blob/e6a6ed8c952a8562f220365c5a45259b2b105657/MdePkg/Library/DxeHobLib/HobLib.c#L422-L472)均先断言再返回空指针。这里记录的是这一版库的实现，其他执行环境仍需分别取证。

## RamDisk 的返回值为什么不足以验收

[入口函数](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/package/UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.c#L326-L353)先查入口参数 HOB。没有匹配条目时直接返回 EFI_SUCCESS。匹配条目的数据区不足 8 字节时返回 EFI_COMPROMISED_DATA。读出的指针为空、没有 4 字节对齐或 FDT 头检查失败时，也会返回 EFI_SUCCESS。这三类分支均不会调用 PublishInitrd。

只有通过上述检查才进入[载荷选择](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/package/UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.c#L212-L256)。先判断嵌入式载荷邮箱，条件不成立时再读 /chosen 的 linux,initrd-start 和 linux,initrd-end。两个属性各自允许 4 或 8 字节，结束位置必须大于起点。邮箱无法替代先前的入口 HOB 检查。

[后续发布](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/package/UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.c#L257-L322)还受压缩格式、解压服务、内存分配和协议安装结果影响。块大小为 512 字节，媒体标为只读。长度向上取整不能证明额外尾部已由本板保留。发布函数返回 void，协议安装状态没有传递到入口返回值。

## 剩余证据和复跑

要将这些分支认定为同一固件的真实路径，仍需实际底树及库绑定、最终模块清单、入口参数 HOB 生产者、同轮 FDT 与内存保留记录，以及块设备协议实际发布的独立证据。这里检查的直接调用既不能排除其他构造函数、外部补丁或加载器生成等价记录，也不能支持新增可用内存的结论。

```powershell
python -B -m unittest discover -s tests -p test_entry_source.py
python -B tools/entry_source.py
python -B tools/entry_source.py --sources
python -B tools/entry_source.py --sources --require-target
```

前两项可脱离源码缓存运行。第三项只核对固定公开文本，成功返回 0。最后一项预期返回 2，保留实机拒绝。文件缺失、摘要漂移或观察到未审阅的行为变化时同样返回 2，并以 invalid 标记覆盖对应报告。
