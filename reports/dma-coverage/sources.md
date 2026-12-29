# O80 UFS 子页核算

只处理已有脱敏数值或自造样例。无设备访问、命令、页表写入或授权。实机结果均为空。

已复核候选分支与 ArmSmmu4K 的提交关联，核对两份原始文本的 Git blob 和 SHA-256。仅据此确定本地数值检查口径，未编译或调用上游接口。

| 源码 | Git blob | SHA-256 |
| --- | --- | --- |
| [ArmSmmu4KLive.c](https://github.com/UniXNU/ArmSmmu4K/blob/1ed0093b003d6f90cbd2f93f01f2c27cb4afeaec/ArmSmmu4KLive.c) | eff36106b78450415f8654f30bd794950df41dd9 | 535db88814deee36b38cf92a258a2e18f15d96c5bcffddaede046f67365a72fa |
| [ArmSmmu4KLive.h](https://github.com/UniXNU/ArmSmmu4K/blob/1ed0093b003d6f90cbd2f93f01f2c27cb4afeaec/ArmSmmu4KLive.h) | 1171102905b33bc953f1d95018f07fb821710a8f | fe97ba73733d7442d7dd07a5c1a78423f730769bac0b31e2b9627c85b13bbbaa |

[离线核对说明](../../docs/dma-coverage.md)
