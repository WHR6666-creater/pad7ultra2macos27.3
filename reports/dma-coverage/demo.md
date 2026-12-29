# O80 UFS 子页核算

只处理已有脱敏数值或自造样例。无设备访问、命令、页表写入或授权。实机结果均为空。

合成会话 16 组。另对两种页长的两份快照逐项移除子页，94 项均被拒绝，未留下部分计数。

| 场景 | XNU 缓冲页 | 已覆盖 4 KiB 子页 | 未映射保护子页 | 含保护区的总字节 |
| --- | ---: | ---: | ---: | ---: |
| 4096-Bank0-legacy-direct | 17 | 17 | 2 | 77,824 |
| 4096-Bank0-legacy-translated | 17 | 17 | 2 | 77,824 |
| 4096-Bank0-mcq-direct | 17 | 17 | 2 | 77,824 |
| 4096-Bank0-mcq-translated | 17 | 17 | 2 | 77,824 |
| 4096-Bank1-legacy-direct | 17 | 17 | 2 | 77,824 |
| 4096-Bank1-legacy-translated | 17 | 17 | 2 | 77,824 |
| 4096-Bank1-mcq-direct | 17 | 17 | 2 | 77,824 |
| 4096-Bank1-mcq-translated | 17 | 17 | 2 | 77,824 |
| 16384-Bank0-legacy-direct | 5 | 20 | 8 | 114,688 |
| 16384-Bank0-legacy-translated | 5 | 20 | 8 | 114,688 |
| 16384-Bank0-mcq-direct | 5 | 20 | 8 | 114,688 |
| 16384-Bank0-mcq-translated | 5 | 20 | 8 | 114,688 |
| 16384-Bank1-legacy-direct | 5 | 20 | 8 | 114,688 |
| 16384-Bank1-legacy-translated | 5 | 20 | 8 | 114,688 |
| 16384-Bank1-mcq-direct | 5 | 20 | 8 | 114,688 |
| 16384-Bank1-mcq-translated | 5 | 20 | 8 | 114,688 |

每组含一条容量记录和三条完成记录。逻辑读取长度 151,552 B 是日志样本值。载荷子页跨事件累计出现 38 次，其中容量响应一次。计数不代表传输成功或实机能力。

[离线核对说明](../../docs/dma-coverage.md)
