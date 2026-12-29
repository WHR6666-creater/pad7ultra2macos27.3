# O80 脱敏内存交接与 XNU 对账

**本机尚无硬件数据。** [空表检查](../reports/handoff-record/template.json)保留三个空值，包括固件可交接候选、XNU 管理的物理页总量和运行期空闲量。程序只读已有文件，无法从 Android 的 MemTotal、系统信息截图、标称 12 GB 或静态设备树推算这三项。拿到平板本身也不能补齐固件执行轨迹或 XNU 数据。

新入口限定为 jinghu / O80、12 GiB + 512 GB、原生 macOS 27.3 26C62 和 [Mu d205621](https://github.com/ayyy7128/Mu-XringO1/commit/d2056215c99dee6fc2facd9a0a2dd2490889603b)。旧 Mu 4dccb88 的 [原始导入流程](fdt.md)保持独立。代码没有连接平板、采集设备、修改存储、启动固件、调整权限或执行下载代码的功能。

## 在电脑上复算

从当前工程根目录运行。空表命令按设计返回 2。只有最后一条要求完整本地源码和补充锁。

```powershell
python -B -X utf8 tools/handoff_record.py --demo
python -B -X utf8 tools/handoff_record.py --template
python -B -X utf8 -m unittest discover -s tests -p "test_handoff_record*.py" -v
python -B -X utf8 -m unittest discover -s tests -p "test_xnu_account*.py" -v
python -B -X utf8 tools/handoff_record.py --check-sources
```

[主机算例](../reports/handoff-record/demo.md)覆盖 4 KiB 和 16 KiB 两种目标页长。全部十项动态池定位后，分别比较六项高位池由 Mu 之前的固定 reg 声明、或在 Mu 之后才落实位置的情况。样本另扣 16 MiB 加载器和 48 MiB 内核占用。两段人为指定的 XNU 管理区间共 1,088 MiB，空闲计数对应 128 MiB。它们用于检验计量单位与包含关系，不能当作 7 Ultra 性能数字。

[机器可读算例](../reports/handoff-record/demo.json)保存八种组合。主机测试共 30 项，独立无 refs 副本也全数通过，合成报告与空表报告逐字节一致。[本地源码核对](../reports/handoff-record/sources.json)检查新 Mu 头文件、设备描述符、配置表发布代码及旧锁的静态上限，未编译固件。

## 已有脱敏材料的接收条件

以下为本工程的离线交换格式。未确认现有 Mu 固件或 XNU 会直接输出这种日志。不要为填满空表猜测数值、修改启动过程、把模拟记录改标为实机，或依据本页开展设备操作。

在单独的本地普通目录保存同一次启动、同一轮导出的文件。真实材料应在版本控制外保管，项目已有 private 目录忽略规则。输入文件不超过 2 MiB，record.json 另限 64 KiB。只接受固定文件名，拒绝目录链接、文件链接、UNC 或设备路径。工具不写入输入目录。实际输入的汇总只打印到终端，不回显路径、原始标识、物理区间和记录摘要。

| 文件 | 所需内容 |
|---|---|
| [record.json 空表](../fixtures/handoff-record/record-template.json) | 版本、同轮身份和所有必需文件的原始字节 SHA-256 |
| live.dtb | 大端 FDT v17，已应用覆盖并脱敏。原始解析阶段与配置表副本的脱敏内容需一致 |
| efi.bin | 同轮最终 EFI 描述符数组，版本 1、小端、显式步长，每页 4096 B |
| odynram1.bin | 已复制的 32 B 小端交接记录，依次为 8 B 标记、Bank1 排他末端、总字节数和 Bank1 原始长度 |
| snapshot.json | 同轮设备树副本与 EFI 表身份、地址和摘要，Bank 标签、最终动态池、完整在用区间 |
| trace.json | 独立执行轨迹中可以核实的 PrePi 新解析、配置表发布和最终 EFI 表事件 |
| xnu.json | 内核实际纳入物理页管理的逐段区间、页数和总字节数 |
| free.json | 同一轮中晚于接管时刻的空闲物理页数及对应字节数 |

[四份 JSON 内容空表](../fixtures/handoff-record/payload-templates.json)的 documents 下按文件名给出结构，空白处均为 null。非空常量表示要核实的目标与字段语义，不能证明发生过对应事件。

- capture_id 和 boot_id 使用两个不同的脱敏短标识，每个为 32 位小写十六进制。各文件引用同一组身份。firmware 是脱敏固件版本，mu_image_sha256 为同轮证据里的实际固件映像摘要。无需提供该映像。输入者需独立确认版本与源码的对应关系。
- 删除账户、命令行参数、标识符、随机种子及网络地址。程序拒绝部分已知的敏感 DT 属性，无法自动识别全部私有内容。各阶段对同一副本使用一致的脱敏方式，摘要均基于实际提交的脱敏字节。脱敏后无法保留可验证对应关系时，停止在 blocked。
- 所有地址与页计数使用整数。物理范围采用左闭右开字节区间。monotonic_ns 统一为同一启动的单调纳秒时基，依次满足 PrePi 早于 DXE、DXE 早于最终 EFI、最终 EFI 早于内核接管、内核接管早于空闲计数。跨时钟无法确认先后时不对账。
- 必须有独立记录支持 mode 为 `fresh-fdt`、cache_hit 和 default_used 为 false、parse_ok 为 true。只有 ODYNRAM1 标记或默认上界不足以排除缓存与回退。[原版解析及回退逻辑](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Silicon/Xring/O1Pkg/Include/O1DynamicRam.h#L309-L385)允许在没有本次解析成功结果时保留旧记录或默认值。独立复算再比较轨迹、设备树与二进制中的三个数。
- 配置表副本需与 [O1FdtDxe](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Silicon/Xring/O1Pkg/Drivers/O1FdtDxe/O1FdtDxe.c#L35-L49) 一致，页对齐且完整位于 EFI 启动服务数据中。EFI 表自身需完整位于加载器数据或启动服务数据中。map_key 需与最终轨迹一致。全对账要求 exit_boot_services 为 `success`。
- 仅接受原实机白名单 `XiaoMi,Franklin1-o80-pad` 与 `XiaoMi Franklin1 O80 PAD`。静态 Xring_o1 摘要未获放行。接收子集要求根和 reserved-memory 均使用 2+2 单元，根内存节点为 memory@0，Bank 标签逐一覆盖 3+8+1 GiB。Bank2 已包含在 12 GiB 中，授权量为零。未确认其他型号、其他固件布局或不同转译方式。
- 现阶段要求已锁定的 26 个静态保留区均被覆盖，十项已知池逐个核对。若某池已转为固定 reg，保留节点中的原归属和标记，并从 dynamic 中去掉相应条目。其余池提供实际位置、大小和来源，不能按申请量估算落点。增加的池也须落实。live 至少列出加载器、内核、显示与固件的实际区间，再补齐所有仍占用的其他范围。live_complete 缺失、未知所有权、错误对齐、启用情况改变或来源错绑均会阻断。
- [候选区间核算](../tools/handoff_record_memory.py)从有效 EFI 普通内存与锁定上限的交集出发，扣除全部保留、在用、动态池及主区截断范围，再向内对齐目标页。候选值没有证明加载器窗口可用。该口径不自动回收任何启动服务、加载器、DXE 堆、活动 DMA、内核镜像或未分类内存。
- [XNU 对账](../tools/xnu_account.py)仅接收同轮、地址有序、互不重叠、页对齐且逐段位于所属 Bank 候选中的实际管理页。完整区间总长、管理页数乘页长、管理字节数必须相等。包含仍被排除的内核映像、仅有逻辑地址、仅有系统总容量或缺失物理区间时不能通过。运行期管理页数须与接管计数一致，空闲页不能超出管理页。可回收、缓存、压缩和交换容量均不能代替空闲页计数。分别按 10 GiB 和 11 GiB 计算差额。

### 文件关联

trace.json 中 snapshot_sha256、wire_sha256 绑定同轮的 snapshot.json 和 odynram1.bin。xnu.json 中 handoff_sha256 绑定 [chain 函数](../tools/handoff_record_inputs.py)构造的 JSON 对象，只有 schema、identity 和 files 三个键。files 仅包含前述交接阶段的 snapshot.json、live.dtb、efi.bin、odynram1.bin、trace.json 五份摘要。使用 Python 的 `json.dumps(obj, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)` 生成 ASCII 字节再计算 SHA-256。free.json 中的 xnu_sha256 直接使用 xnu.json 文件字节摘要。最后由 record.json 绑定所有文件。

仅当已独立取得受信任的 record.json 摘要和上述脱敏文件时，以下入口才有意义。变量保存本地目录与独立摘要。程序不负责获取或背书这些原始证据。

```powershell
python -B -X utf8 tools/handoff_record.py --capture $LocalDirectory --manifest-sha256 $ExpectedManifestSHA256
```

若只有交接阶段的五份材料，必须使用仅包含这五份摘要的独立清单，显式加 `--handoff-only`。此时 exit_boot_services 也允许 `not-recorded`，XNU 与空闲量保持 null。完整对账缺材料或矛盾时不会自动降级。

状态 `record-consistent` 只说明提交的文件内部一致。SHA-256 用于检测混用和改动，无法证明设备、固件映像或日志的真实来源。所有结果保持 `device_verified=false`、`provenance_proven=false` 和 `boot_authorized=false`。失败退出 2，不保留部分对账结果。
