# 新增提交对照

本次从 GitHub 逐个读取 9 个 P0 和两个关联项目的目标分支。核对时刻 2026-12-29 07:16:46 UTC。MiCode 采用 dijun-v-oss，正式版候选采用 feat/macos-27.3-26C62。相对当日较早的增量锁，9 个 P0 中只有主线前进。

- [UniXNU 主线](https://github.com/UniXNU/UniXNU/commit/c06ca3c49d1a3e18144421c80aa4386181f73b8c) 的 67 处差异均为设备登记与文档。jinghu 登记逐字段相同，仍指定 26C5035r。[同名设备的记录](https://github.com/UniXNU/UniXNU/blob/c06ca3c49d1a3e18144421c80aa4386181f73b8c/docs/zh/devices/jinghu.md)提到 16 KiB 和 ARM64e，仅有主机工作。

- [26C62 候选分支](https://github.com/myendless1/UniXNU/commit/324387f44c2f580043a719cf342329ec154811bc)变更 3 个组件指针和两个构建脚本。构建号、配置、内存补丁及解析器树对象未改。原候选检查仍指向 bc328341，未切换工程或运行两个新脚本。

| 组件 | 变化 | 对 O80 的含义 |
|---|---|---|
| [GopFramebuffer](https://github.com/UniXNU/GopFramebuffer/compare/e70e4541cecadf244c7518a02c61aac7d0250f8c...bef225b7055784c64dfe45be32a65a6fa9a50c04) | NativeLegacyDisplay 的显示寄存器访问条件 | 涉及 sheng 待机时序，无法确认 O80 退出固件后的扫描输出 |
| [NativeMetal](https://github.com/UniXNU/NativeMetal/compare/4e179c0a32cd1b8ac79e2e3c5f3e533c741a26c9...53e5a785e897978dbbd2f6cfc839520ea3b910ad) | pm4-a740 渲染实现 | 对应 Adreno 740/750，不能填补 G925 Metal 的空缺 |
| [ArmSmmu4K](https://github.com/UniXNU/ArmSmmu4K/compare/caa70b01196ddc4c19f464076478aece48e1e389...1ed0093b003d6f90cbd2f93f01f2c27cb4afeaec) | 4 KiB 实时映射代码与测试 | 只能参考记录粒度和边界，不能据此假设 O80 有可用的 DMA 映射 |

按路径核对 Git 树、GitHub 子模块比较记录及 14 份本地文本。部分文件只比对象与变更路径，未逐一阅读全部正文。未获取发行包或系统文件。

[各分支](heads.json) · [差异与哈希](summary.json) · [此前的 P0 记录](../refresh-20261229/index.md)
