# HID Digitizers 主机复核

只运行本机的四个独立 C 模块，逐字节对照标识、描述符、特性及模拟报告。两个 Apple ARM 目标均只做静态分析。

| 核对项 | 数量 |
|---|---:|
| descriptors_and_features | 4 |
| existing_cover_samples | 7 |
| invalid_state_rejections | 35 |
| length_guard_checks | 20 |
| logical_contacts | 3514 |
| mutations_rejected | 1930 |
| mutations_valid_shape | 1790 |
| native_pad_batches | 61 |
| native_touch_batches | 372 |
| null_or_bad_packet_calls | 6 |
| reports_compared | 952 |
| sample_roundtrips | 433 |
| split_samples | 156 |

变异样本有时仍是合法坐标或时标。结构校验无法验证记录真实性。未验证 IOHID、硬件触控、实际扫描时间或手势。
