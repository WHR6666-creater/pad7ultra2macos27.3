# UFS 读日志与 SMMU 子页覆盖

[独立核对器](../tools/dma_coverage.py)将一份已有 [UFS 脱敏日志](ufs-handoff.md)和同轮 SMMU 数值记录交叉比对。它不读取设备或物理内存，不生成或写入页表项，不发送命令，不创建映射。当前只有合成资料，实机 SMMU 状态、UFS 容量、实际读取量和可用内存仍为空。

## 固定参考

[26C62 候选提交 324387f](https://github.com/myendless1/UniXNU/tree/324387f44c2f580043a719cf342329ec154811bc/kits) 中的 `kits/ArmSmmu4K` 指向 [1ed0093](https://github.com/UniXNU/ArmSmmu4K/tree/1ed0093b003d6f90cbd2f93f01f2c27cb4afeaec)。[静态核对报告](../reports/dma-coverage/sources.md)列出两份文本的 Git blob 与 SHA-256。核对器只读取锁定文本，不编译或调用任何上游接口。

- [Live.c 第 3 至 25 行](https://github.com/UniXNU/ArmSmmu4K/blob/1ed0093b003d6f90cbd2f93f01f2c27cb4afeaec/ArmSmmu4KLive.c#L3-L25)使用 4 KiB 粒度，输入地址位宽为 32 至 48，输出物理地址位宽为 32、36、40、42、44 或 48。它还定义了较大的连续范围。这里的 4 KiB 行是对观测覆盖范围的统一拆分，不能据此推出硬件叶表项个数。
- [Live.c 第 100 至 116 行](https://github.com/UniXNU/ArmSmmu4K/blob/1ed0093b003d6f90cbd2f93f01f2c27cb4afeaec/ArmSmmu4KLive.c#L100-L116)区分范围、表页重叠与属性冲突。[Live.h 第 30 至 43 行](https://github.com/UniXNU/ArmSmmu4K/blob/1ed0093b003d6f90cbd2f93f01f2c27cb4afeaec/ArmSmmu4KLive.h#L30-L43)定义状态和世代字段。[Live.c 第 916 至 921 行](https://github.com/UniXNU/ArmSmmu4K/blob/1ed0093b003d6f90cbd2f93f01f2c27cb4afeaec/ArmSmmu4KLive.c#L916-L921)分别处理成功更新和失效状态。
- 以上是通用组件的源码约束。它们不能证明这台 O80 使用了该组件、实际启用了翻译、属于某个流或上下文，也不能确认硬件缓存一致性。本文采用的脱敏记录格式是本项目的离线约定。

## 可复算的样本

```powershell
python -B -X utf8 tools/dma_coverage.py --demo
python -B -X utf8 tools/dma_coverage.py --check-sources
python -B -X utf8 tools/dma_coverage.py --template
python -B -X utf8 -m unittest discover -s tests -p 'test_dma_coverage*.py' -v
```

[合成报告](../reports/dma-coverage/demo.md)包含 16 组完整交接样例，覆盖 Bank0 和 Bank1、legacy 和 MCQ、同址和翻译两种路径以及两种 XNU 页长。样例固定使用 64 KiB 载荷区。每组有一次容量应答和三次只读完成记录，各事件载荷覆盖的子页数依次为 1、16、16、5。合计 38 是跨事件访问次数，同一子页可被重复计入。

| XNU 页长 | 每页的 4 KiB 子页 | 描述区子页 | 载荷子页 | 两侧未映射保护子页 | 含保护区的租用量 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 4 KiB | 1 | 1 | 16 | 2 | 76 KiB |
| 16 KiB | 4 | 4 | 16 | 8 | 112 KiB |

两种页长各取一组会话，从前后两份快照依次移除每个子页，2 × (19 + 28) 共 94 个反例全部拒绝。拒绝时不保留部分计数。[24 个单元测试](../tests/test_dma_coverage.py)在当前工程和不含 `refs` 的副本中均通过。`--check-sources` 和后续正式记录检查另需本地锁定的公开源码。`--template` 仅在标准输出中给出空白字段形状，每个数组只展示一条空行。

## 只读接收约定

接收器只检查已获授权、已脱敏的本地文件。需要完整 [d205 交接与 XNU 对账材料](handoff-record.md)、`ufs-log.json` 及 `smmu-coverage.json`。清单、UFS 日志和子页日志各自需要独立保存的原始文件 SHA-256。缺少 XNU 区间、空闲计数或相关来源时拒绝，不回退到仅交接模式。每份日志最大 2 MiB。

```powershell
python -B -X utf8 tools/dma_coverage.py --capture $LocalDirectory --manifest-sha256 $Manifest --log-sha256 $UfsDigest --coverage-sha256 $CoverageDigest
```

该模式只向终端输出统计摘要或固定错误码。输入完整且一致时状态为 `record-consistent`，仍需人工复核。失败时为 `blocked`。两者退出码均为 2，避免将离线一致误用为硬件放行。`--demo` 与 `--check-sources` 检查成功时退出码为 0。

### 证据如何关联

1. `binding` 重复绑定交接身份、清单、五文件交接摘要、UFS 日志原始摘要、队列和同一租用范围。先调用原 UFS 检查器重算合法物理区间、排除项、完成状态、缓存同步标记和保护页摘要，再检查子页。任何来源混用、未知字段、陈旧日志或末笔完成异常均阻断。
2. `profile` 仅接受有明确证据的低位 IOVA 空间。`scope_tag` 为同一观察范围的随机匿名标记，采用 64 个小写十六进制字符。控制器总线位宽、SMMU 输入位宽和完整物理位宽分别核对。UFS 的 `direct` 需要同址翻译观测，单纯总线与物理地址相等不足以证明通过 SMMU。`translated` 必须与 UFS 的总线及完整物理地址逐页一致。仅保留低位即可得到相同总线地址时，本检查器保守拒绝这种歧义。
3. `protected` 按物理地址递增，要求两个完整的保护页和独立的表存储范围记录，可另外列出精确到字节的其他保护范围。保留项即使只碰到载荷尾部一个未使用字节，也会阻断整段。描述页、载荷页与两个保护页必须全部位于同一可核对的 Bank 内，排除池、保留区、已管理内存和 Bank2。
4. `samples` 恰有两次观察，位于第一笔准备之前和最后一笔核对之后，均在租用时间内。`observations` 按起始保护页、描述页、载荷页、结束保护页排序。父页和子页编号都从 0 开始。每行恰为 4,096 字节。已覆盖行的物理地址和总线地址必须与 UFS 父页及子页偏移吻合。保护行 `guard-absent` 同时标识应受保护的物理间隔和相邻总线间隔，不代表两者之间存在映射。
5. `attribute_tag` 是属性等价性的匿名标记。一个父页内不得混用不同属性，保护行必须为空。两次观察的范围和属性必须完全一致。状态需要已准备、未失效且处于当前上下文。`interval` 还要求覆盖整个传输序列的连续观察证据，世代为非零值，变化、遗漏、故障和别名计数均为 0。仅有两份相同快照不足以排除中途变化。
6. `events` 按 UFS 原顺序逐条对照。记录中的事件摘要、请求与完成标记、描述区及载荷地址、载荷长度、实际涉及的子页数、保护摘要、开始结束时间和前后世代均需匹配。`observations_sha256` 与 `event_sha256` 分别对观察数组和原始 UFS 事件对象调用 [record_digest](../tools/mu_dynamic.py) 计算，使用键排序、紧凑分隔、ASCII 转义且不含尾部换行的 JSON 字节。文件级摘要仍以原始文件字节为准。

连续性、同址路径、无别名和授权都需要独立可信来源。检查器只能识别已提交记录中的缺失或矛盾，不能证明未记录的行为从未发生。没有可审计的观察材料时，实机状态保持未知。
