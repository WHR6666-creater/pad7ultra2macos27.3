# O80 CPU、GIC 与计时器离线核对

**现在能在主机上核对十核拓扑、GIC 重分发器归属、虚拟计时器中断和时间换算。** 样例全部由软件构造，真实 O80 的启动状态、计数器频率和 arm64e 运行能力仍未知。本模块不发送 IPI，不唤醒 CPU，不编程计时器或访问硬件。

## 源码给出的边界

| 项目 | 来源和本机处理 |
| --- | --- |
| CPU 拓扑 | [MiCode O1_cpu.dtsi](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/soc/O1_cpu.dtsi#L10-L61) 给出四簇，成员数为 2、2、4、2。校验器按 cpu-map 的引用查找 CPU，核对十个唯一 MPIDR 亲和性、PSCI 和 SMC。存在容量字段时另核对 362、532、558 三档静态数值 |
| 启动编号 | [SMP 补丁](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/patches/xnu/01-xring-o1-smp-mpidr-mask.patch) 将对应平台的早期匹配范围扩展至 Aff1 和 Aff0。[十核补丁](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/patches/xnu/02-xring-o1-max-cpus-10.patch) 调整了目标的核数上限。匹配报告使用完整规范化亲和性 |
| GICv3 | [MiCode O1_gic.dtsi](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/soc/O1_gic.dtsi#L7-L21) 声明一个重分发器区域，十个槽，每槽跨度 256 KiB。重分发器的亲和性决定归属。[ArmCpu 的查找逻辑](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/ArmCpu/ArmCpu.cpp#L510-L531) 遇到末槽停止。样例刻意打乱槽位和 CPU 编号，拒绝重复、缺失和过早结束 |
| 启动阶段 | [ArmCpu 的辅核初始化](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/ArmCpu/ArmCpu.cpp#L832-L854) 将正在运行的辅核记为步骤 7。检查记录需为每个辅核提供无失败的最终状态。引导核使用本地字段值 0 表示不适用 |
| 中断 | [O1_timer.dtsi](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/soc/O1_timer.dtsi#L11-L18) 定义的 PPI 为 13、14、11、10。[Mu O1Pkg 的 INTID](https://github.com/ayyy7128/Mu-XringO1/blob/d2056215c99dee6fc2facd9a0a2dd2490889603b/Silicon/Xring/O1Pkg/O1Pkg.dsc.inc#L22-L33) 依次为 29、30、27、26。虚拟计时器用 27，不能把 11 直接填进 INTID |
| 触发标志 | 允许 SoC 公共层的低电平标记，或 MiCode 的十核掩码与该标记的组合。标准宏定义见 [Linux arm-gic.h](https://raw.githubusercontent.com/torvalds/linux/master/include/dt-bindings/interrupt-controller/arm-gic.h) 与 [irq.h](https://raw.githubusercontent.com/torvalds/linux/master/include/dt-bindings/interrupt-controller/irq.h)。存在其他编码时先阻断复核 |

[公共层 DTS](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/dts/xring-o1.dtsi#L17-L26) 将 38.4 MHz 记为同处理器 **violin** 的原始计数器频率。O80 的设备树可以缺少时间基准属性。检查器在属性缺失时保留空值，仍要求独立的逐核计数器证据。若给出的频率和当前来源不符，就要求重新审查。

[04 计时器补丁](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/patches/xnu/04-xring-o1-timebase-24mhz.patch#L144-L187) 在硬件频率为 38.4 MHz 时可将 Mach 时间基准设为 24 MHz，默认比值 5/8。补丁还允许不缩放。只读模型分别覆盖这两种配置，没有假定最终系统已经启用补丁。

- 原始计数向 Mach 时间转换时按 5/8 向下取整，使用商和余数避免 64 位乘法溢出。
- 超时值按 8/5 向上取整。超过 31 位正数上限时仅报告第一段上限，并置位后续重设标记。此标记为本地模型的提醒，未执行计时器操作。[补丁换算和裁剪](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/patches/xnu/04-xring-o1-timebase-24mhz.patch#L38-L86)

## 输入和输出

[来源摘录](../fixtures/cpu-boot/source.json) 独立于 [合成记录](../fixtures/cpu-boot/synthetic.json)。[主机核验程序](../tools/cpu_boot.py) 使用已有 FDT v17 解析器，在内存中生成一个精简测试树。默认不写出 DTB。本地 [C 层](../drivers/handoff/JinghuCpuBoot.c) 复用 `jh_platform_check`，附加完整路由和时钟换算。失败时返回空的 CPU 路由。

如果后续已有经授权取得的离线材料，可向同一工具同时传入 `--trace` 指定脱敏记录、`--dtb` 指定匹配的完整设备树。它们仅作为本地普通文件读取。没有随附实机采集脚本。

- 记录格式参考合成样例。实机材料的 `kind` 为 `capture`，目标为 `jinghu`、O80、12+512 和 26C62。目标构建号仅用于隔离记录。固件标识与预期固件需相符，另需脱敏批次编号和 DTB 的 SHA-256。勿提供设备序列号、账号、完整日志或令牌。
- `cpu_index` 为按 O80 参考拓扑归一化后的 CPU 序号，`mpidr` 仅含亲和性字段。`gicr_affinity` 取重分发器的规范化亲和性值，`gicr_slot` 为区域内序号。样本顺序和槽位顺序均可变化。每核需具备递增的原始计数、中断确认、在线状态和辅核阶段。
- 真实 DTB 和十核事件缺一时无法完成运行记录检查。固件名、批次编号和摘要的一致性不能独立认证来源。成功也只表示给定记录内部一致，工具始终阻断实机验收。报告不回写原始数据、文件名、固件标识、批次编号或逐核时间戳。

## 复跑

```powershell
python -B -m unittest discover -s tests -p test_cpu_boot.py -v
python -B tools/cpu_boot.py
python -B tools/cpu_boot.py --sources
python -B tools/cpu_boot_native.py --analyze
python -B tools/cpu_boot.py --require-device
```

第三条使用已锁定的 MiCode、Mu 和玄戒公共源码，复核旧版及更新版 Mu 的 CPU 与 GIC 声明。第四条只编译本地 C 模型，检查两个 Darwin 目标。最后一条预期退出 2。

19 项离线测试通过。[原生对照结果](../reports/cpu-boot/native-analysis.json) 覆盖 128 条有效、1,801 条无效记录，8,210 次原始时钟换算、8,208 次超时换算、7 个亲和性测试及一个无效超时测试，C 与 Python 结果一致。另见 [合成 FDT 与源码交叉核对](../reports/cpu-boot/synthetic-sources.json)。这些数据不能推断实机性能、功耗或睡眠唤醒能力。
