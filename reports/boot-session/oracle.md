# 以锁定的 DarwinBoot 源码复核内存表

用未改的 MemoryWindow.h 复算 24 张分阶段合成图和 2000 组随机图，其中 1096 组需要合并排除段，1384 组外部段超过槽位。逐字节比较两张表、末端填充、写入边界和起点排名。零差异。没有执行固件。

[原始头文件](https://github.com/UniXNU/DarwinBoot/blob/e27fa7b0708023282b7bc9850e2b913efe96b51c/DarwinBootPkg/Driver/MemoryWindow.h)
