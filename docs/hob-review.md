# 入口参数 HOB、FDT 副本和 initrd 范围

**目前无法确认 O80 实际底树是否发布了所需的入口参数 HOB。** 配置表存在、驱动被打包、函数返回成功都不能独立证明 initrd 已发布。此页仅说明严格的 `jh_hob_review` 路径，所有例子均为合成数值。没有读取系统镜像、介质或真实物理地址，没有构造固件 HOB 或注册设备。

## 为什么需要两条独立证据

- [Mu d205 的 O1FdtDxe](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Silicon/Xring/O1Pkg/Drivers/O1FdtDxe/O1FdtDxe.c#L25-L50)读取专有交接信息，核对 FDT 头和 2 MiB 上限，按 EFI 页分配 Boot Services Data 副本，再安装标准 FDT 配置表。该文件没有证明另一个组件也会创建入口参数 HOB。
- [同版动态内存组件](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Silicon/Xring/O1Pkg/Include/O1DynamicRam.h#L352-L377)对原始地址还有范围与 8 字节对齐限制。其单独解析上限为 4 MiB，完整联调按 DXE 的 2 MiB 上限收紧。
- [UniXNU 71222d 的 UniXNURamDiskDxe](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/package/UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.c#L326-L354)首先查找特定入口参数 HOB，取出原始 x0。该路径在缺少 HOB 时直接返回成功，未进入 initrd 处理。入口没有使用标准配置表替代这一条件。
- [initrd 来源选择](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/package/UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.c#L213-L270)另有邮箱和压缩格式。只有已有记录明确表明未选用替代邮箱且来源为未压缩的 `/chosen` 区间时，才适用本核算。对其他格式保持未知，不尝试读取、解压或推断长度。

[源码核对报告](../reports/hob-review/sources.md)列出已有锁中的 Git blob 和 SHA-256，仅静态阅读。71222d 是所查消费端的源码版本，不能据此推断 26C62 实机固件包含该模块。

## 核对规则

[Python 层](../tools/hob_review.py)先复算完整 [d205 交接记录与 XNU 物理计数](handoff-record.md)，验证独立清单、五文件摘要、来源标签和每份数据的同轮身份。原始 FDT、DXE 副本和实际交接使用的脱敏 FDT 必须独立提供，大小和完整字节均一致。只收到一次配置表观测时不能补写另一条 HOB 证据。

[只读 C 核验器](../drivers/handoff/JinghuHob.c)通过 [C/C++ 接口](../drivers/handoff/JinghuHob.h)接收三份各有独立长度的本地 FDT 字节串、归一化观察值和其他占用区的整数区间。调用方负责确认入口参数 GUID 的匹配数、来源、身份和完整树语义。接口不接受原始 HOB 链、initrd 字节或设备路径，不把记录中的整数转换为指针。

1. 入口参数 HOB 和标准 FDT 表各需唯一匹配。上游入口仅检查数据区至少 8 B，当前记录子集只接受恰好 8 B。原始交接 x0 必须与 HOB 记录的 x0 及原始树位置一致。原件按 8 B 对齐，保留范围完整处于 1 MiB 至 4 GiB 的低位窗口内。
2. 标准表记录指向 DXE 副本。副本与原件分别保留，分配大小必须等于树长度按 4 KiB 向上取整后的值，并核对 EFI Boot Services Data 归属。两条观测都应在 PrePi 后、最终 EFI 快照前。HOB 查找可以早于或晚于标准表安装，不从时间顺序推断同源。
3. 核对大端 FDT v17 头、区段和保留表边界，按 `/chosen` 的两个独立属性读取半开区间。通用 C 片段检查支持单、双地址单元。本地要求两个端点与根节点的地址宽度一致，O80 完整记录仍沿用双单元限制和原有设备白名单。
4. 有效长度为 `end − start`，必须为正。[上游扇区取整](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/package/UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.c#L289-L310)针对长度进行。起点即使未按 512 B 对齐，也不应把绝对终点直接取整。边界检查先排除整数溢出，再核对 `start + rounded_bytes` 不超过同轮独占保留区的末端。
5. 非整扇区需要独立的安全尾部观察与精确字节数。只要少一个字节，或与其他占用、保留、动态池、Bank2、已接管 XNU 范围冲突，就阻断整条记录。只在冲突核算中排除本条 initrd 自己的两条精确记录，不回收任何页面。观察标记本身不证明尾部内容安全。
6. C 出错时清零所有可写输出。通过只表示输入可相互对照，实机底树、入口参数 HOB、配置表安装、实际 initrd 长度和发布状态均维持空值。

## 复测

```powershell
python -B -X utf8 tools/hob_review.py --demo
python -B -X utf8 tools/hob_review.py --check-sources
python -B -X utf8 tools/hob_review_native.py
python -B -X utf8 -m unittest discover -s tests -p 'test_hob_review*.py' -v
```

[合成会话](../reports/hob-review/demo.md)覆盖 4 KiB 和 16 KiB 页、Bank0 和 Bank1、两种查找顺序以及有无尾部取整，共 16 组。例中 16,403 B 的范围按 33 个扇区计为 16,896 B，需另有 493 B 尾部证据。样例只含范围和脱敏树，没有载荷。

[独立 MSVC 对照](../reports/hob-review/native.md)仅编译本工程的 `JinghuHob.c`。供整板复用的 [run(lib)](../tools/hob_review_native.py) 对两个地址宽度分别遍历 512 种余数，共 2,115 次调用，接受 1,024 次，拒绝 1,089 次，另有两个空参数控制，和 Python 核算无分歧。独立命令还对上面 16 组完整会话复核。[23 个单元测试](../tests/test_hob_review.py)在工程与无参考仓库的副本中均通过。源码检查需要本地锁定文本，通用测试无需下载或编译上游代码。
