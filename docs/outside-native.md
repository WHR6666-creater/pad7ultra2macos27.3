# 低区窗外内存的独立 C 核算

[只读 C 实现](../drivers/handoff/JinghuOutside.c)和 [C/C++ 头文件](../drivers/handoff/JinghuOutside.h)提供 `jh_outside_account`。这是一个针对脱敏记录的核算接口。传入的数组和输出缓冲区均为受调用方约束的本地副本。物理地址只参与无符号整数算术，没有地址解引用、页映射、DMA 授权、分配、设备探测或系统调用。没有实机数据，实际接管量和空闲量仍未知。

## 复测

```powershell
python -B -X utf8 -m unittest discover -s tests -p 'test_outside_native*.py' -v
python -B -X utf8 tools/outside_native.py
```

第一行仅用标准库，12 个测试在工程与无 `refs` 副本中均通过。启动样例沿用 [已有源表快照](../reports/memory/source-delta.json)。第二行使用本地 MSVC 2022 Community 的 x64 环境，仅编译 `JinghuOutside.c`。中间文件在 `build/outside-native`，编译信息走标准错误，核算结果为标准输出中的 JSON。无需重建整个板级工程。没有运行任何 ARM 代码。

[差分检查](../tools/outside_native.py)同时使用 [XNU 低区模型](../tools/xnu_outside.py)和 [启动交接核对](../tools/boot_session.py)。一条有效记录必须同时匹配八个字节计数、候选槽数、所有候选区间和未用槽的零值。每次调用前用非零值填满输出。失败时检查所有输出字节归零，同时检查输入没有被改写。以下为本次合成回放。

| 检查组 | 数量 | 判定依据 |
| --- | ---: | --- |
| 4 KiB 和 16 KiB 固定边界 | 104 | 页长、跨洞、DRAM 下界与上界、64 槽、8,192 段接管记录、禁用、溢出、上限 |
| 独立逐页枚举 | 512 | 固定种子，按页逐一核对是否与任意保留字节相交，不调用区间相减函数生成预期值 |
| 配对计数反例 | 512 | 在相同布局下把拒绝页数增加一页，必须拒绝 |
| 启动交接样例 | 8 | 动态加载全部 `boot_session_demo.variants()`，包括部分页和自动窗口 |
| C 和 Python 合计 | 1,136 | 接受 552，拒绝 584，分歧 0 |

另外 8 项 C 接口检查涵盖空输出、缺失结构、非空数组缺指针、无效上限标志、未启用却携带非零上限以及合法空数组。这些没有计入差分总数。单元测试中的样本复用同一套输入，不重复累计。

已用 [主机库校验器](../tools/host_board.py) 核对现有工程产物，并在 MSVC 和 Clang 两套 x64 库上分别调用 `exercise(bind(lib))`。两套库各自得到相同的 552 次接受、584 次拒绝和 8 项接口检查结果，本表只计一次。

## 接口和边界

- `JhOutsideSpan` 保存 `start` 和 `size`，均为字节，范围左闭右开。输入已经过上游的来源、同轮绑定及交接表核对。C 层只验证整数几何与计数，不认证来源，不替代 EFI 所有权检查。
- `wire` 是窗外原始区间，`held` 是不得接管的保留区，各自最多 64 个。`managed` 是同轮 XNU 在主窗起点之下的实际接管区间，最多 8,192 个。每组都按地址递增，允许相邻，禁止重叠。非空数组必须有足够长度的本地缓冲区。输出必须与输入分离。
- `page_size` 只接受 4,096 或 16,384。`kernel_pa` 非零并按页对齐，必须在 DRAM 基址与末端之间，允许等于任一边界。`wire` 和 `managed` 都要求整页。`held` 可精确到字节。基址加长度必须可表示为无符号 64 位数。
- 只有完整落在 DRAM 下界和主窗起点之间的窗外项进入低区核算。跨边界的项整段计入 `ignored_bytes`。高位尾段及合成的 32 至 33 GiB 区间均不会自动增加可用量。禁用路径保留原始统计，候选量为零。
- 每个来源区间单独扣除保留字节，剩余片段向内收整页。两个相邻来源仍分别占槽。拆分后超过 64 个候选槽时整批拒绝，不截断。接管记录可以横跨相邻候选槽，任何一页缺口都会阻断。
- 覆盖跨度按 `page_size × (page_size / 8)` 向外取整，两种页长对应 2 MiB 和 32 MiB。跨度至多 4 GiB，上端不能超过主窗起点，向上取整不能溢出。该跨度包含中间空洞，不可计为候选量。
- `enabled` 和 `has_report_limit` 只接受 0 或 1。接管页数、拒绝页数和显示上限先按 64 位接收，再拒绝超出 32 位的值。无上限时两个上限字段必须都为零。有上限时允许上限为零。显示量按接管字节与上限取小，不改变接管页数。

每轮都要求以下关系同时成立。

```text
raw_bytes      = ignored_bytes + held_or_disabled_bytes + eligible_bytes
eligible_bytes = adopted_bytes + refused_bytes
adopted_bytes  = adopted_pages × page_size = managed 区间总长度
refused_bytes  = refused_pages × page_size
```

## 启动交接中的合成反例

八组样本均提供 1,376.4375 MiB 低区候选，模拟只接管 64 MiB，并明确拒绝其余 1,312.4375 MiB。自动窗口把显示增量限制为 32 MiB，其余样本显示 64 MiB。覆盖跨度随页长变化，4 KiB 页对应 2,604 MiB，16 KiB 页对应 2,624 MiB。高位未计入量又随交接选择变化。上述数字只用于证明这些量需要分开记录，不能外推为小米 Pad 7 Ultra 的实际内存、空闲量或 Bank2 授权。

[启动交接样例](../tools/boot_session_demo.py) · [独立单元测试](../tests/test_outside_native.py)
