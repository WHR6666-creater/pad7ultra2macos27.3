# Jinghu 系统与 ABI 核对

目标为 macOS 27.3 正式版 26C62。输入为 synthetic，核对结果为 **matched**。

| 证据 | 内容 |
| --- | --- |
| profile | macos-27.3-26C5035r |
| ABI 架构 | arm64 |
| 最终解析 | 27.3 / 26C62 / target |
| 产物 | 27.3 / 26C62 / target |
| 清单 ABI | kernel, MockPlatform, MockDisplay |
| 产物 ABI | kernel, MockPlatform, MockDisplay |

本检查仅核对证据一致性。无法据此认定已编译、可启动或兼容实际硬件。

