# O80 UFS 只读日志与 RAM 交接核对

[新入口](../tools/ufs_handoff.py)读取已经脱敏、已经存在的日志。没有介质路径、控制器访问、命令生成、存储枚举、分区识别或数据载荷接口。[旧主机模拟器](storage.md)仍只支持合成请求。本模块直接核对已发生事件的记录，不会通过伪造 synthetic 标志调用旧请求器。

**当前没有平板实测数据。** 所有报告保留设备容量、实际读取量、物理分区与实际队列模式为 null，读取命令发出数为 0。即便输入文件内部一致，也不授权 DMA 或任何设备操作。

## 已核对的边界

- [MiCode 设备树](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/soc/O1_ufs.dtsi#L39-L43)声明 MCQ 16 个硬件队列、深度 64 和 ESI。实际模式须来自同轮记录，不能由设备树猜测。
- [Mu 的 O1UfsDxe](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Silicon/Xring/O1Pkg/Drivers/O1UfsDxe/O1UfsDxe.c#L216-L233)保留 legacy 状态检查。[传输头文件](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Silicon/Xring/O1Pkg/Drivers/O1UfsDxe/O1UfsTransport.h#L548-L647)分别描述两种完成记录和容量响应。已将 4dccb88 本地源码的 SHA-256 与 d205621 树中对应 Git blob 逐一复核，两份均相同。没有编译或执行这些上游文件。
- 只接受有起止空闲证据的串行记录，每次一项在途。legacy 记录限定一个队列，深度最多 32，固定单槽。MCQ 仅支持具有独立提交和完成索引、同一队列身份且索引按深度循环的记录，限定 16 队列、深度最多 64。没有实现 MCQ 驱动、模式切换、并行调度或中断处理。缺少完整证据、乱序或多笔并发一律阻断。

## 文件和关联

使用 [d205 交接格式](handoff-record.md)的本地脱敏目录，另需一份同轮 `ufs-log.json` 和两份独立取得的摘要，分别对应 record.json、ufs-log.json。可参考 [空表](../fixtures/ufs-handoff/log-template.json)。空表没有容量、片区或 DMA 默认值。真实材料应在版本控制外保管。只对事先已有的普通文件执行检查，真实输入汇总仅写终端。

```powershell
python -B -X utf8 tools/ufs_handoff.py --capture $LocalDirectory --manifest-sha256 $ExpectedManifestSHA256 --log-sha256 $ExpectedLogSHA256
```

默认全对账要求交接和 XNU 计数链全部成立。仅有前五项交接材料时，须显式使用 `--handoff-only` 和专用清单，结果会标明未核对 XNU 区间。失败不自动降级。摘要只能检出混用和改动，无法独立证明来源。

1. 记录采用 `jinghu-ufs-detached-v1` 格式。identity 与交接清单逐字段一致，record_sha256 绑定清单文件字节，handoff_sha256 使用交接文档中的五文件规范化摘要。epoch 是本轮队列代号，media 是本轮介质的脱敏代号，两者均为非零整数。不得填入真实序列号。普通 LUN 只核对 0–3，容量、片区、队列与事件必须一致。
2. slice 来自 `explicit-normal-readonly-slice` 的既有授权记录。所有 LBA 范围为半开区间，必须有独立保护清单，保护首尾块和其他禁用范围。任何重叠均阻断整段。容量只能从首笔成功的 READ CAPACITY(16) 日志取出。capacity16_hex 是 32 B 响应的十六进制副本，capacity_sha256 绑定解码后的原始字节。当前仅支持 4096 B 逻辑块、额外字段全零的子集。单一普通 LUN 的 512 GiB 检查只用于排除不合理数量级，不能推断末块。
3. dma 的来源限定 `observed-page-map`。同轮物理地址租用范围含前保护页、一页已记录的命令描述区、最多 64 KiB 载荷暂存区和后保护页。整段必须落在同一 Bank 的一个连续候选区内。允许区由接收器重算，日志不能自设白名单。排除 DXE、保留项、在用区、池、截断尾区和整个 Bank2。完整材料另排除 XNU 已管理区间。只比较记录，不分配、映射或写入任何地址。
4. pages 按物理顺序逐页描述中间的描述区与载荷区，不包含保护页。`direct` 要求物理与总线地址一致，`translated` 要求有明确的不同地址。两者都要求逐页连续、无重叠、符合 4 KiB 或 16 KiB 目标页长。控制器总线宽度只接受明确的 32 或 64 位，连同边缘保护范围检查。高位物理地址若用于 32 位总线，须有明确逐页低位翻译，不能截断高位。
5. 所有事件位于最终 EFI 记录之后、租用释放之前。全对账还须先释放再接管。prepared_ns、submitted_ns、completed_ns、checked_ns 使用同一单调时钟，严格递增。请求及完成代号匹配，跨笔单调递增，索引从 1 连续计数。缓存同步和保护页前后摘要缺失、发生改变、应答不完整或介质代号不符均不采信。
6. events 第一项仅表示已有容量记录，lba 和 blocks 为零。随后 1–64 条为 `read-10` 记录，方向均为 `from-device`，每条 1–16 个逻辑块。按 first_read 及 requested_blocks 核对连续覆盖和字节数。不能输入设备命令、镜像或介质内容。
7. completion_hex 仅包含完成后的 20 B 字段。legacy 截取 UTRD 的半开区间 [8,12) 和 [16,32) 顺序拼接，MCQ 截取 CQE 的 [0,20)。核对小端状态、地址与布局，MCQ 还需核对 SQid。当前只接受额外状态位为零的保守子集。response_hex 是 32 B 成功应答副本，核对 LUN、标签、状态、残量和附加字段。容量响应或最后一笔完成无效时不会输出任何已通过的部分计数。

## 主机复算

```powershell
python -B -X utf8 tools/ufs_handoff.py --demo
python -B -X utf8 tools/ufs_handoff.py --template
python -B -X utf8 -m unittest discover -s tests -p "test_ufs_handoff*.py" -v
python -B -X utf8 tools/ufs_handoff.py --check-sources
python -B -X utf8 tools/ufs_handoff_native.py
```

[合成对照](../reports/ufs-handoff/demo.md)共 32 组。人工设定每条日志合计 37 块，分为 16、16、5 块，只统计 151,552 B，没有实际数据。17 个独立 Python 测试在无 refs 副本中同样通过。[空表](../reports/ufs-handoff/template.json)预期返回 2，[源码检查](../reports/ufs-handoff/sources.json)需要已锁本地文本和 Git 树。

[本机独立 C 层](../drivers/storage/JinghuUfsHandoff.c)只导出 [jh_ufs_handoff_check](../drivers/storage/JinghuUfsHandoff.h)，输入均为调用方提供的有界记录和整数区间。外层负责核实清单、来源、单一 Bank 候选、排除清单、缓存与保护摘要。C 层不读物理指针。成功仅输出算术摘要，失败输出清零。[MSVC 复算](../reports/ufs-handoff/native.json)含 128 项有效和 322 项预期拒绝记录，逐项符合 Python 对照。仅编译本工程自有代码。
