# 内存审计器用法

`tools/jinghu_memory.py` 是无第三方依赖的离线程序，读取独立 JSON，绝不访问物理内存。`drivers/handoff/JinghuMemory.c` 使用独立的区间端点扫描，负责检查归一化后的记录。C 模块不解析固件、不执行内核加载。`tools/jinghu_fdt.py` 的输入另见 [FDT 说明](fdt.md)。

## JSON v1

示例见 [o80-synthetic.json](../fixtures/o80-synthetic.json)。根字段如下。

| 字段 | 约束 |
|---|---|
| schema_version、kind | 整数 1，synthetic 或 capture。任何类型的输出都没有设备验证标记 |
| device、board、build | jinghu、O80、26C62。build 是目标条件，不能证明已持有系统 |
| source、firmware | 简短脱敏来源与固件标识，拒绝占位词 |
| installed_bytes、page_size | 物理容量声明和来源页大小。12 GiB 型号，合成微型测试允许缩小。输出分别按 4096、16384 计算 |
| ram | 每条提供 start、end 或 size 二选一、source、bank。bank 为 Bank0、Bank1、Bank2。owner 缺省只表明 RAM 声明，显式未知会被排除 |
| windows | 区间、source、owner。仅 conventional 可进入初筛，runtime 与受限或未知 EFI 属性排除。合成的已归一化许可可略去 attributes。原始 EFI 必须经过二进制导入器 |
| exclude | 区间、source、reason。所有保留、未知所有权、设备、显示、DMA、固件及动态池均在此处扣除 |
| capture_id、expected_firmware、mu_commit | capture 还需同次脱敏标识、独立预期固件标识、所用 Mu 完整提交，逐条 EFI 属性和本地锁定源码。源表只收窄许可。须人工核清所用固件与源码的对应关系 |

十进制整数、十进制数字串与带 0x 的十六进制字符串均可。布尔、浮点和负数无效。所有地址按无符号 64 位、左闭右开处理，终点也必须可编码为 uint64。先检查原始记录的设备、固件、来源一致性与所有权冲突，合并同类区间，求 RAM 与许可交集，扣除全部排除，再逐 Bank 向内收缩到完整页。不同 Bank 不会跨边界拼页。静态候选与动态授权交集的差额可在原始 records 和剔除表中追溯。

`tools/linked_replay.py` 只在内存中造出一份故意过宽的合成 EFI 图，测试 DTB、EFI、Mu 和 MiCode 同时限制结果。对只有 synthetic 且未绑定 mu_commit 的普通夹具，算法不会引入本机源码地址，因而可在全新目录做逐字节测试。对 capture 或已绑定静态上限的输入，缺任何必要源码、版本错配、Bank 标签越界都会拒绝。

## 输出与退出码

- `0` 表示完成脱机计算，写入指定目录的 `summary.json` 和 `summary.md`。pages 中的数值是候选，xnu_owned_bytes 与 runtime_free_bytes 保持 null。没有可信的交接日志就无法计算实机接管量。
- `2` 表示输入损坏、缺字段、错板错版、缺少许可或所有权冲突，输出 blocked，覆盖上一次同名结果。E_UINT64 表示数字不可表示，E_OWNER_CONFLICT 表示权限互斥，E_STATIC_BINDING 表示源码或固件身份不符。输入解析失败时只返回短错误码以免报告泄露原文。
- C 端区间引擎接受最多 1024 条标准化输入，输出由调用者预分配。JH_MEMORY_INVALID、JH_CONFLICT、JH_FULL 和 JH_EMPTY 均返回可读记录数 0，不得读取临时缓冲区。Bank2 始终隔离。C 端不替代上游身份、版本和动态池审计。

## 板级交接与日志

`tools/o80_platform.py` 从 MiCode O1_cpu、O1_gic、O1_timer 与 Mu O1Pkg.dsc.inc 取声明，和 O1 公用 DTS 交叉核对。厂商 cpu-map 分簇为 2+2+4+2，Mu 注释用了 2+4+2+2，PCD 只固定总核数与簇数。保留差异，使用实际 cpu-map 验证合成事件。仅据注释无法证明硬件拓扑。

`drivers/handoff/JinghuPlatform.c` 处理普通缓冲副本，核对各核唯一性、计数单调、虚拟计时器中断和 IPI 确认，解码 Mu DEBUG 环形区写入位置。未把 7S Pro 的计时频率带入板级 DTS。日志区完全位于 pstore 内，各系统对 pstore 子区的划分及先后顺序待核。仅允许在私有目录处理已脱敏的数据副本。
