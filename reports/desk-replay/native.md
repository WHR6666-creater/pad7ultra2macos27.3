# 桌面合成序列的主机 C 对照

仅编译项目自有模块。主机 C 与 Python 对照同一份合成记录。

| 项目 | 数量 |
|---|---:|
| gop | 1 |
| series | 15 |
| touch_init | 6 |
| touch_batches | 610 |
| hid_events | 45 |
| cover_steps | 40 |

额外时序对照 1207 组，含 468 组预期拒绝。另有 2 组空指针检查。

arm64 与 arm64e 两个 Apple 目标仅用 clang-tidy 静态分析，未使用 SDK、链接 XNU 或访问设备。
