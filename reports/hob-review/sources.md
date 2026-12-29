# O80 的 FDT 来源和 initrd 边界

仅核对来源和范围。没有读取系统镜像、生成 HOB、创建块设备或确认实际发布。实机底树、入口参数 HOB 和 initrd 状态均未知。

d205 的 O1FdtDxe 安装标准 FDT 配置表。71222d 的 UniXNURamDiskDxe 查找独立的入口参数 HOB。已检查文本本身不能证明有其他组件创建了所需 HOB。

| 已锁公开文本 | Git blob | SHA-256 |
| --- | --- | --- |
| [O1FdtDxe.c](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Silicon/Xring/O1Pkg/Drivers/O1FdtDxe/O1FdtDxe.c) | 80a502a9a0a6697045554e83e777bbfdca04daa7 | 6d7c010b370afff8f052531258f87995a5306440ae667a496bb804289e8aac2c |
| [O1DynamicRam.h](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Silicon/Xring/O1Pkg/Include/O1DynamicRam.h) | e7d245d9457390d161783651f67f2d733d1bf0eb | 46ec3d2471bb413e69e8efb176585ae523a9cb552d597b4b6dc1009f1c75f319 |
| [UniXNURamDiskDxe.c](https://github.com/UniXNU/UniXNU/blob/71222d64edd2abc26488368adf49898a08c5b0ed/package/UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.c) | fb997cedf15c6d9957dd0a5dc0f698dc69000e45 | 22398430f7fc3509dc04f2c30b86249de54868158498980590428f5965fbb919 |

[只读核对说明](../../docs/hob-review.md)
