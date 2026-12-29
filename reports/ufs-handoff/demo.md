# O80 UFS 与动态内存交接

状态 **synthetic-only**。

只核对脱敏的既有记录。未探测介质、访问分区、生成设备命令或设置 DMA。

以下均为人为指定的合成记录，容量和计数不代表实际配置。

| 页长/范围/Bank/队列/映射 | 只读日志字节 | 含两侧保护页的覆盖 B | 记录的映射页数 |
|---|---:|---:|---:|
| 4096-handoff-Bank0-legacy-direct | 151,552 | 77,824 | 17 |
| 4096-handoff-Bank0-legacy-translated | 151,552 | 77,824 | 17 |
| 4096-handoff-Bank0-mcq-direct | 151,552 | 77,824 | 17 |
| 4096-handoff-Bank0-mcq-translated | 151,552 | 77,824 | 17 |
| 4096-handoff-Bank1-legacy-direct | 151,552 | 77,824 | 17 |
| 4096-handoff-Bank1-legacy-translated | 151,552 | 77,824 | 17 |
| 4096-handoff-Bank1-mcq-direct | 151,552 | 77,824 | 17 |
| 4096-handoff-Bank1-mcq-translated | 151,552 | 77,824 | 17 |
| 4096-full-Bank0-legacy-direct | 151,552 | 77,824 | 17 |
| 4096-full-Bank0-legacy-translated | 151,552 | 77,824 | 17 |
| 4096-full-Bank0-mcq-direct | 151,552 | 77,824 | 17 |
| 4096-full-Bank0-mcq-translated | 151,552 | 77,824 | 17 |
| 4096-full-Bank1-legacy-direct | 151,552 | 77,824 | 17 |
| 4096-full-Bank1-legacy-translated | 151,552 | 77,824 | 17 |
| 4096-full-Bank1-mcq-direct | 151,552 | 77,824 | 17 |
| 4096-full-Bank1-mcq-translated | 151,552 | 77,824 | 17 |
| 16384-handoff-Bank0-legacy-direct | 151,552 | 114,688 | 5 |
| 16384-handoff-Bank0-legacy-translated | 151,552 | 114,688 | 5 |
| 16384-handoff-Bank0-mcq-direct | 151,552 | 114,688 | 5 |
| 16384-handoff-Bank0-mcq-translated | 151,552 | 114,688 | 5 |
| 16384-handoff-Bank1-legacy-direct | 151,552 | 114,688 | 5 |
| 16384-handoff-Bank1-legacy-translated | 151,552 | 114,688 | 5 |
| 16384-handoff-Bank1-mcq-direct | 151,552 | 114,688 | 5 |
| 16384-handoff-Bank1-mcq-translated | 151,552 | 114,688 | 5 |
| 16384-full-Bank0-legacy-direct | 151,552 | 114,688 | 5 |
| 16384-full-Bank0-legacy-translated | 151,552 | 114,688 | 5 |
| 16384-full-Bank0-mcq-direct | 151,552 | 114,688 | 5 |
| 16384-full-Bank0-mcq-translated | 151,552 | 114,688 | 5 |
| 16384-full-Bank1-legacy-direct | 151,552 | 114,688 | 5 |
| 16384-full-Bank1-legacy-translated | 151,552 | 114,688 | 5 |
| 16384-full-Bank1-mcq-direct | 151,552 | 114,688 | 5 |
| 16384-full-Bank1-mcq-translated | 151,552 | 114,688 | 5 |
