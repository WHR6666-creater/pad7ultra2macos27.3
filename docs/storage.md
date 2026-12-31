# O80 只读 UFS 主机原型

新工作见[双系统的 256 GB 保留与 GPT 检查](dual-boot.md)。下文的 UFS 传输模型维持旧边界。新增的 [O80Dual](../boards/jinghu/bringup/O80Dual.c) 单独检查脱离介质的 GPT 副本，不自动把候选空间传入 UFS。

**host-verified，设备链路 blocked。** [JinghuUfs.c](../drivers/storage/JinghuUfs.c) 和 [接口](../drivers/storage/JinghuUfs.h) 独立实现了读取请求检查、READ(10) 分块、命令编码和应答校验。它们没有 MMIO、设备枚举、文件系统、介质写入、分区识别或外部命令透传接口。全部回放只使用内存中的合成数据，无法挂载存储。

在工程根目录运行下列命令。

```powershell
python -m unittest discover -s tests -p "test_ufs*.py" -v
python tools/ufs_host.py
```

第一条检查只接收不可变 bytes 的 [内存响应器](../tools/ufs_replay.py)，只需 Python 标准库。第二条从源码重编本地 C11 模块并逐块交叉核对。Windows 使用 MSVC 14.41.34120 的 x64 编译器和 10.0.22621.0 SDK，配置限于该子进程。该模块另经 /W4 /WX 的 x64 /analyze 和 x86 仅编译检查，复核了两种 COFF 的机器类型。仅在 x64 上执行回放。对象和 DLL 均写入忽略的 build/storage。Linux 复算分支使用已安装的 cc，本轮只在 Windows 验证。

## 只读接口

1. 每次请求新建全零 `JhUfsPlan`，将同一会话的容量载荷、普通 LUN、明确分区范围及 DMA 契约提供给 `jh_ufs_open`。方向必须为读取。命令不接受任意 CDB。只允许合成记录，证据位仅模拟前置条件。LUN 同时由容量上下文、分区记录和请求指定，值须一致。原型仅处理 0–3 的普通 LUN。没有默认 LUN、默认分区或全盘退路。
2. 解析 32 B 的 READ CAPACITY(16) 响应副本，当前只覆盖 4 KiB 逻辑块和 32 位 LBA。使用逻辑块的半开范围，保留首尾块。切片必须另外排除所有表项、原 Android 与用户数据。这里没有解析 GPT，也没有根据 512 GB 推算末 LBA。
3. 分配窗口以字节计，须覆盖连续有效载荷和前后各一页保护区。不允许与排除表相交，要求明确的地址宽度、直接 DMA 映射、缓存同步、队列静止及缓冲区独占。调用方须明确使用 JH_UFS_BANK0 或 JH_UFS_BANK1 枚举，原始编号和全零默认值均不接受。未获许可的 Bank2、未知映射和不明归属一律阻断。32 位控制器的检查涵盖保护页末端。模型将 DMA 地址当作整数，绝不转成指针。
4. `jh_ufs_next` 每次最多生成 16 个块或暂存区容量中的较小者。每块返回 32 B UPIU 请求和 16 B PRDT，分别使用大端命令字段及小端地址和长度。只允许一个在途请求。标签回绕时，还需独立请求代号与递增分块序号一致。
5. `jh_ufs_complete` 要求确定完成、标识一致、保护区完整、OCS 为零、应答为无附加字段的规范成功帧且实际字节数精确。任何错误均隔离当前计划，不能继续或将残缺数据计算为已完成。调用者须独占计划并串行调用。体积、守卫和状态均是仿真约束，尚未实现硬件缓存操作或控制器接管。

## 对照依据与阻断

| 来源 | 已核对内容 | O80 处理 |
|---|---|---|
| [XringUfsBlock.cpp @ 4293930](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringUfs/XringUfsBlock.cpp) | 第 38–40、97–99、401–470、657–667、730–799 行，24A446 的 IOKit 对象大小、固定 LUN、只读方向门和 16 块分片 | 借用分层和保守分片思路。没有沿用 7S Pro 的 LUN 或假定 26C62 二进制接口 |
| [O1UfsDxe.c @ 4dccb88](https://github.com/ayyy7128/Mu-XringO1/blob/4dccb88119fe24788c847506da57f095996b7e79/Silicon/Xring/O1Pkg/Drivers/O1UfsDxe/O1UfsDxe.c) | 第 64–74、198–212、382–448、559–566、772–830 行，普通 LUN、legacy 状态、地址宽度和保护页 | 只模拟已授权的空闲 legacy 队列。缺少 iommus 或 dma-ranges 本身无法证明 DMA 可达 |
| [O1UfsTransport.h @ 4dccb88](https://github.com/ayyy7128/Mu-XringO1/blob/4dccb88119fe24788c847506da57f095996b7e79/Silicon/Xring/O1Pkg/Drivers/O1UfsDxe/O1UfsTransport.h) | O1UfsPrepareRead、O1UfsBuildDescriptors、O1UfsVerifyUtrd、O1UfsParseCapacity16 | BSD-2-Clause-Patent。仅在单独的[主机测试适配器](../tests/test_ufs_compare.c)中引用已审阅的纯内存头，编译前复核 SHA-256。丢失时单独记 skipped，摘要不符则阻断。未修改或打包第三方源码 |
| [MiCode O1_ufs.dtsi @ 0b42621](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/soc/O1_ufs.dtsi#L13-L46) | SoC 描述包含控制器和 MCQ 资源，启用了 MCQ 与 ESI | 不能从 Linux 配置断言固件交接时的工作模式。遇到 MCQ 或未知模式直接阻断，不切换队列 |

## 验证记录

[本机报告](../reports/storage/native.json)记录了 258 次内存回放、1 次仅核对大 LBA 边界的请求、5475 个分块。分块均与 Python 独立编码及 Mu 头文件测试结果逐字节一致。37 块样例拆为 16、16、5。325 个无效请求全部拒绝，270 组应答及在途状态故障全部隔离。覆盖应答 256 个逐位变化、完成状态、软件编号、LUN 与 tag 截断、提前返回短分块等。单独的 12 项 Python 测试包括对全部非 READ(10) 操作码的拒绝。

仍缺同一块 O80、同一固件的只读存储范围授权、真实容量与队列模式、DMA 和缓存可达性证据、26C62 IOKit 头文件及 ABI 复核。获取任何实机材料前需另行授权。
