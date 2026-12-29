# XNU 公开源码局部编译

使用 26C62 候选工程指定的 xnu-12377.121.6 基线。它需要平台补丁，不能据此认定和目标系统 ABI 相同。以下只编译公开源码并检查可重定位目标文件、静态库及符号引用。未链接或运行内核。

| 编译目标 | 未改动的源码单元 | 可对应板级导入的名字 | 尚待内核提供 |
|---|---:|---|---|
| arm64-apple-macos27.3 | 8 | _bzero, _memcpy | ___stack_chk_fail, ___stack_chk_guard |
| arm64e-apple-macos27.3 | 8 | _bzero, _memcpy | ___stack_chk_fail, ___stack_chk_guard |
| arm64e-apple-ios27.0 | 8 | _bzero, _memcpy | ___stack_chk_fail, ___stack_chk_guard |

每个目标含复制、清零、零值比较、WKdm 的 4 KiB 与 16 KiB 压缩和解压，以及一份只读数据表。两个页长都是独立的函数，未选择实机页长。逐成员核对归档与索引。符号名相符不代表已完成链接、调用或页压缩测试。

在未指定处理器的内核私有头模式下，strncmp.s 在 proc_reg.h 明确拒绝该配置。另用公开头模式作单独比较，不纳入库。保留编译器的栈保护依赖，未提供伪实现。完整构建还需要兼容的板级配置、内核工具链、SDK、生成头和必要材料。

[源码与许可](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/APPLE_LICENSE) · [XNU 汇编目录](https://github.com/apple-oss-distributions/xnu/tree/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm64) · [对象与依赖](summary.json) · [板级编译](../arm-board/build.md)
