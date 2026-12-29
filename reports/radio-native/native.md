# MT6639 主机原生对照

C 与 Python 使用同一批合成事件。接收与预期拒绝均逐步核对。

| 检查 | 数量 |
|---|---:|
| fixture_steps | 62 |
| legacy_steps | 18 |
| decoder | 22444 |
| ownership | 30 |
| uart | 400 |
| state_pairs | 949 |
| random_hid | 2028 |

另核对空指针、序号与票号溢出。arm64 和 arm64e 只做静态分析，没有 Apple SDK 或设备访问。
