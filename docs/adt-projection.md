# Apple 扁平设备树的离线投影

[投影器](../tools/adt_projection.py)从主机内存中的合成 Apple 扁平设备树中提取 `/chosen` 下六个内存字段，按 [boot_view](../tools/boot_view.py) 的字段顺序生成只包含根节点和 `chosen` 的规范视图。它不修改原有 [启动交接核对](boot-session.md)，没有读取原始设备树文件、解密、连接设备或保存完整树的入口。

## 复测与结果

```powershell
python -B -X utf8 tools/adt_projection.py --demo
python -B -X utf8 -m unittest discover -s tests -p 'test_adt_projection*.py' -v
python -B -X utf8 tools/adt_projection_native.py
```

前两条使用 Python 标准库和工程内的[内存源表快照](../reports/memory/source-delta.json)。[20 个单元测试](../tests/test_adt_projection.py)在主工程和无 `refs`、无构建产物的副本中均通过。最后一条使用已有的锁定公开源码和本机 MSVC 2022 Community，在 Windows x64 运行独立对照。两条工具命令成功时退出码为 0。

| 项目 | 本次离线结果 |
| --- | --- |
| 完整交接重放 | 8 组现有合成会话，每组分别把 `chosen` 放在根节点的首位、中间和末位，24 次均与原会话完全一致 |
| 投影长度 | 每组完整合成树 32,768 B，规范投影 868 B，均保留原始长度字段和投影文件摘要 |
| 属性排序 | 六个目标属性全部 720 种排列均得到同一投影 |
| 不完整输入 | 从一份 1,428 B 的紧凑样例逐字节截取所有不完整前缀，1,428 个均由 Python 拒绝 |
| XNU 只读对照 | 同一批 744 个合法合成输入，逐字段核对长度与值共 4,464 次，分歧为 0 |

[Python 回放](../reports/adt-projection/demo.md)与 [XNU 只读对照](../reports/adt-projection/native.md)复用同一批成功样本。报告只包含计数、长度、状态与参考源码摘要。未保存完整合成树、无关属性值或地址。没有实机记录，实际内存和空闲量仍未知。

## 保留的字段

| 规范顺序 | 路径 `/chosen` 下的属性 | 数据约束 |
| ---: | --- | --- |
| 1 | `darwinboot-memory-size` | 小端 64 位，256 MiB 至 16 GiB，以 2 MiB 为步长 |
| 2 | `darwinboot-memory-floor` | 小端 64 位，允许零。本地子集使用 4 KiB 对齐的下界 |
| 3 | `darwinboot-memory-excluded` | 1 至 64 个 16 B 槽，排除项保留 4 KiB 粒度，包括 16 KiB XNU 页中的部分保留 |
| 4 | `darwinboot-memory-outside` | 1 至 64 个 16 B 槽，有效段至少 1 MiB，起点和长度均按 64 KiB 对齐 |
| 5 | `dram-base` | 小端 64 位，按 4 KiB 对齐 |
| 6 | `dram-size` | 小端 64 位，非零且按 4 KiB 对齐，基址加长度不能溢出 |

两张表各自按地址升序，拒绝相互重叠、无效长度和空槽后的非空项。这里处理的是交接时已经填入数值的表。DarwinBoot 在更早阶段检查某些表槽是否为空的要求不适用于此时的观测。投影器不猜测缺失字段，也不把选中范围直接算作授权内存。

## 结构与路径约束

- [XNU 头文件](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/pexpert/pexpert/device_tree.h#L49-L90)定义节点的两个 32 位计数、32 B 属性名和 32 位长度。[读取代码](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/pexpert/gen/device_tree.c#L109-L178)按四字节边界前进，同层后继需要跳过前一个节点的整棵子树。
- 本地检查采用有界迭代栈。输入是不可变字节串，必须和声明长度完全一致，最多 2 MiB。根深度为 0，最大深度 64，节点最多 4,096 个，属性总数最多 32,768 个，单节点最多 1,024 个属性。这些是本项目检查上限，不代表所有 Apple 系统的通用限制。
- 每个节点必须有唯一 `name` 属性，其非空 ASCII 值以单个 NUL 结束，名称最长 63 B。属性名最长 31 B，固定名称区的尾部与对齐填充均须为零。允许无关的空属性和非整数字长的值，按长度跳过内容。拒绝未终止名称、路径分隔符、点路径、大小写混淆、重复同层名称以及重复属性。
- 根节点限定为 `device-tree`，`chosen` 必须是唯一的直接子节点。拒绝另一路径下的 `chosen`、`chosen@…` 或同名内存字段，也不接受未知 `darwinboot-memory-` 属性。节点名可以排在其他属性之后。允许无关的子树、兄弟节点和同级不同属性。
- [DarwinBoot 的树遍历](https://github.com/UniXNU/DarwinBoot/blob/e27fa7b0708023282b7bc9850e2b913efe96b51c/DarwinBootPkg/Driver/DarwinBoot.c#L322-L428)按属性长度读取。[独立窗外表查找](https://github.com/UniXNU/DarwinBoot/blob/e27fa7b0708023282b7bc9850e2b913efe96b51c/DarwinBootPkg/Driver/DarwinBoot.c#L687-L708)按四字节步长比较名称，并单独处理长度最高位。为避免解释分歧，本地拒绝带高位标志的长度，以及结构化属性头之外另一个可被对齐扫描命中的窗外表名称。

## 独立对照与使用边界

[主机对照程序](../tools/adt_projection_native.py)核对锁文件、Git blob、原文件及选定片段的 SHA-256，保留原始版权声明和许可。仅抽取 XNU 节点结构、范围检查、遍历、[路径查找](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/pexpert/gen/device_tree.c#L451-L491)和[属性读取](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/pexpert/gen/device_tree.c#L597-L632)相关片段，并使用本地包装处理整数溢出和断言。仅对已经过 Python 完整校验的合法合成树调用这些读取规则。任何失败样本都只进入本地 Python 检查。独立测试库及许可留在 `build/adt-projection`，未编译 DarwinBoot 或完整内核。

完整重放使用原 `boot_args` 中的树长度，投影替换的是脱敏视图本身。主机检查对比原始投影字节和既有清单摘要，既不改写清单，也不重新绑定已经变更的字段。即使单独解析结构成功，仍须经原有交接链核对窗口、保护区、EFI 表以及同轮 XNU 计数。现有六字段视图本身无法证明一份未提供的原始树中没有重复路径或额外属性。
