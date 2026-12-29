# O80 显示、触控和键盘盖离线验证

本模块只处理普通内存里的字节和数据结构。驱动核心为独立 C11 实现，公开了 C++ 可调用的函数，另有 Python 标准库对照实现。没有执行第三方驱动，没有连接总线、写寄存器、装载固件、访问账户或发送系统输入事件。合成样本中的位置、基线、时间顺序和阈值只用于回归。

| 功能 | 状态 | blocked |
| --- | --- | --- |
| GOP 参数校验及同次内存交接核对 | host-verified | 缺实际 GOP、LiveFDT、EFI 和启动阶段标识 |
| P1/P2/P3 面板静态字段与模式交叉检查 | host-verified | 缺本机面板 build ID、实际帧提交及扫描输出记录 |
| GT7997F 两种离线采样表示、矩阵处理、跟踪和 HID 逻辑输出 | host-verified | 缺 O80 对应固件的无触碰及十字定位脱敏帧、Darwin IOHID 接收器 |
| WN8030 键盘盖 RX68 子集及中断释放 | host-verified | 仅合成数据，缺 O80 键盘版本、状态包结构和盖板姿态实测 |
| GPIO、供电、SPI/I²C、唤醒、IOKit 连接和面板刷新驱动 | planned | 需要 26C62 SDK/ABI、同板交接证据及另行授权 |
| GOP 亮屏、WindowServer 到桌面、GPU 硬件合成、120 Hz、高刷恢复和唤醒 | planned | 分别需要可重复的 O80 日志，均未实测 |

## 复算

从工程根目录运行下列命令。前七项只需 Python 标准库，测试不依赖 refs。后面三项分别需要本地 MiCode 快照、C 编译器和 clang-tidy。

```powershell
python -m unittest discover -s tests -p "test_gop*.py" -v
python -m unittest discover -s tests -p "test_input*.py" -v
python tools/gop.py --input fixtures/input/gop-synthetic.json --out reports/input/gop.json
python tools/gop_handoff.py --input fixtures/input/gop-handoff.json --out reports/input/gop-handoff.json
python tools/input_replay.py --input fixtures/input/gt7997f-synthetic.json --out reports/input/gt7997f.json
python tools/input_demo.py
python tools/input_pogo.py --input fixtures/input/pogo-synthetic.json --out reports/input/pogo.json
python tools/gop_panels.py
python tools/input_native.py
python tools/input_analyze.py
```

本轮 15 个 GOP/面板测试和 27 个输入测试均通过，失败和跳过均为 0。输入测试含固定种子的 100 轮小规模穷举最优匹配对照。独立原生验证见 [native.json](../reports/input/native.json)，其中错误输入被如期拒绝也计为通过。MSVC x64 以 C11、/W4、/WX 和 /O2 编译 5 个本地模块，动态库仅置于 build/input。固定种子 498032。

| 本机 C 与 Python 对照 | 检查量 | 结果 |
| --- | ---: | --- |
| GOP 模式 | 503 | 88 接受，415 拒绝 |
| 触点移动、旋转和 HID 逻辑报告 | 1044 帧 | ID、阶段、坐标和活动数相同 |
| 损坏触点帧与重复 HID ID | 12 + 4 | 拒绝且无新报告 |
| 原始表示解码和残差 | 160 + 640 | 160 对照一致，640 损坏输入被拒绝 |
| 键盘盖状态转换 | 1024 步 | 279 活跃、622 停用、123 畸形，结果逐步一致 |

另用 clang-tidy 17.0.3 的 arm64-apple-darwin 目标做静态分析。首轮分析发现中位数内部函数若收到零长度可能读取未初始化值，已加范围检查、初始化并复测。5 个 C 文件在指定检查集下无警告。此检查通过编译器内建整数类型提供最小 stdint.h，只证明这部分独立 C 代码的静态检查结果。没有使用 macOS SDK 或链接内核，详见 [analyzer.json](../reports/input/analyzer.json)。

## 显示与 Bank0

- [Mu-XringO1 的 O1GopDxe.c](https://github.com/ayyy7128/Mu-XringO1/blob/4dccb88119fe24788c847506da57f095996b7e79/Silicon/Xring/O1Pkg/Drivers/O1GopDxe/O1GopDxe.c#L262-L424) 在 DiscoverLiveDpuFramebuffer 中从 DPU 读取活动图层，也有 PCD 回退值，部分分支会调整裁剪和步幅。O1GopDxeInitialize 对外交付 BGRX8，PixelsPerScanLine 为像素数。框架的硬件 Fmt 与 GOP 枚举需分别记录。命令模式的刷新定时器在 [O1GopOnExitBootServices](https://github.com/ayyy7128/Mu-XringO1/blob/4dccb88119fe24788c847506da57f095996b7e79/Silicon/Xring/O1Pkg/Drivers/O1GopDxe/O1GopDxe.c#L164-L184) 中取消。即便 Boot Services 内显示正常，接管后持续刷新的责任仍需验证。
- [MemoryMapLib.c](https://github.com/ayyy7128/Mu-XringO1/blob/4dccb88119fe24788c847506da57f095996b7e79/Platforms/Xiaomi/jinghuPkg/Library/MemoryMapLib/MemoryMapLib.c) 声明的 Display Reserved 为 [0x20000000, 0x34200000)，共 322 MiB。默认 3200×2136、每像素 4 字节、无行填充的一帧需 27,340,800 字节。剩余保留区的缓冲、命令列表及固件所有权未知，**整段保持隔离**。不能把显示预留减去一帧后加回 Bank0。
- drivers/display/JinghuGop.c 校验 64 位地址加法、行长乘法、支持的像素格式、缓冲长度和 0/90/180/270 度旋转。拒绝 BitMask、BltOnly、零或未按 4 字节对齐的基址。tools/gop.py 检查 O80 目标几何并输出需排除的完整 GOP aperture。tools/gop_handoff.py 再把同次采集的设备、构建号、固件和 capture_id 对上内存报告，要求整个缓冲位于已声明 Bank0 及明确显示保留区，并排除 Conventional、TEE 和其他冲突。单字节缺口也阻断。该项不授权映射。
- [MiCode 显示选择器](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_display_overlay.dtsi#L235-L265) 按 build_id 选择。三份面板定义都有双 DSI、每路 1600×2136、DSC 切片 800×24 和 120/90/60 Hz 三种时序。下表来自 [静态字段和文件哈希](../reports/input/panels.json)，提取器只匹配所锁源码的已知语法，没有编译完整设备树。面板 build ID 与 OS 构建号分开记录。

| 版本 | build_id（十六进制） | 60 Hz 模式 TE | 垂直前肩 | VRR 类型 |
| --- | --- | ---: | ---: | ---: |
| [P1](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/panel/dsi_panel_o80_42_02_0a_p1_dualdsi_dsc_cmd.dtsi#L147-L159) | 00、10、11 | 60 | 2300 | 2 |
| [P2](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/panel/dsi_panel_o80_42_02_0a_p2_dualdsi_dsc_cmd.dtsi#L182-L194) | 40、41、50 | 60 | 2300 | 2 |
| [P3](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/panel/dsi_panel_o80_42_02_0a_p3_dualdsi_dsc_cmd.dtsi#L196-L208) | 80、81、C0 | 120 | 64 | 3 |

P3 在 60 Hz 模式也有每秒 120 个 TE 信号，故仅计 TE 会高估刷新率。tools/gop_panels.py 的 evaluate_capture 要求分别输入实测帧率和 TE。高刷验收还需独立对照 WindowServer 每秒不同帧的提交与实际扫描输出。触控报告频次另外计量。

## Goodix 触控

[MiCode O80 overlay](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_overlay.dtso#L426-L467) 的 dw_spi9/xiaomi_touch@0 使用 Goodix、21360×32000 和 10 倍坐标精度。[Windows 项目说明](https://github.com/ayyy7128/O1-WoA-Drivers/blob/b3fec281e2fbdb24ae8d24b7b5734ba7933235fc/README.md#L13) 将 jinghu 的 GT7997F 与 violin 的 NT36536 分列。输入工具拒绝 O81A、violin 和 NT36536。Linux 的 [实际配置](https://github.com/ayyy7128/jinghu-linux/blob/592599bcb171bcc1840cb4dfe0aa0816c29fdad2/rootfs-overlay/etc/jinghu-touchd.conf) 为 51 行、76 列、invert_y=1。WoA 的 [矩阵投影](https://github.com/ayyy7128/O1-WoA-Drivers/blob/b3fec281e2fbdb24ae8d24b7b5734ba7933235fc/drivers/touch/goodix_7997f_jinghu/o1touch.c#L1463-L1475) 与默认 Rotation=3 组合后也对应横屏 X 沿列、Y 沿反向行。最终轴向仍需 O80 实测点。

| 输入配置 | 边界与检查 |
| --- | --- |
| linux-thp-field-le-v1 | [jinghu-touchd.c](https://github.com/ayyy7128/jinghu-linux/blob/592599bcb171bcc1840cb4dfe0aa0816c29fdad2/tools/jinghu-touchd/jinghu-touchd.c#L301-L305) 按 thp_frame 成员起点加 186 读取原生 int16。仅接受显式标注小端的 9100 字节字段，排除 tp_frame 前缀、mmap 槽和完整 SPI 帧。无可核实的字段级整帧校验和。|
| woa-full-tlv-le-v1 | [o1touch.c 的头和子块](https://github.com/ayyy7128/O1-WoA-Drivers/blob/b3fec281e2fbdb24ae8d24b7b5734ba7933235fc/drivers/touch/goodix_7997f_jinghu/o1touch.c#L1069-L1125) 与 [全帧校验](https://github.com/ayyy7128/O1-WoA-Drivers/blob/b3fec281e2fbdb24ae8d24b7b5734ba7933235fc/drivers/touch/goodix_7997f_jinghu/o1touch.c#L1675-L1697) 支持明确的小端解释。检查 16 字节头、ready、长度、头部字节和、全帧 16 位字和、序号及所有 TLV 边界，要求唯一 type 10 和 12 + 7752 字节的严格子块。偏移逐帧推导。合成样例为 198 字节，丢失子块即阻断，禁用偏移兜底。|
| residual-u16-51x76-v1 | 已转正、已去噪的非负残差，按 [行,列,值] 稀疏列出，缺省 0。此时行号已按横屏方向整理，避免二次反转。|

两种原始表示不可互换。WoA 文档的 120 Hz 与 [o1touch.c 主循环注释](https://github.com/ayyy7128/O1-WoA-Drivers/blob/b3fec281e2fbdb24ae8d24b7b5734ba7933235fc/drivers/touch/goodix_7997f_jinghu/o1touch.c#L2716-L2720) 描述的 60 Hz 不同。任何帧率均未写入板级默认配置。

1. tools/input_demo.py 在内存构造两份表示，含行列共模干扰、序号 255 回绕、单点、双点和抬起，[两路结果](../reports/input/raw-replay.json) 相同。tools/input_raw.py 的 replay_raw 和 decode_raw 接口可处理已有的独立脱敏字节。JSON 数据结构见 input_demo.demo，quiet 是 3 至 31 个奇数个无触碰样本，frames 是事件序列，各元素有递增 sequence 与 data_b64。不存在基线、存在断帧或未知轴向时不从偏移试探。
2. JinghuRaw.c 分离解码和滤波，要求调用方给定校准基线。Python 校准对每一格取无触碰样本中位数，再按基线减原始值、减行中位数、减列中位数处理。数值范围和偏移限制为参考驱动的保守筛选值，尚无本机标定。相邻两指将会因八连通而合并，长时漂移、自适应基线及丢帧后的重新校准尚需实测。
3. JinghuThp.c 对面积合格区域计算加权质心，最多十点。按跳变门限约束最小总平方位移，匹配数优先，释放后同帧不复用 ID。单个错误帧不改变历史状态。调用方在断流前须提交独立空帧释放所有触点，再重新初始化。工作区由调用方预分配。JinghuHid.h 单独定义逻辑 digitizer 批次，含接触 ID、阶段、活动数和 0–65535 绝对坐标。尚未接入 IOHID，也未确定目标系统描述符。

## 键盘盖

[O80 的 dw_i2c10/nanosic@4c 与霍尔定义](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_overlay.dtso#L764-L828) 显示 nanosic,803。上游 Linux [README](https://github.com/ayyy7128/jinghu-linux/blob/592599bcb171bcc1840cb4dfe0aa0816c29fdad2/README.md#L17) 报告磁吸键盘和触控板可用，当前快照的路径索引未提供内核 nanosic_driver 实现。以下差异限制互用范围。

- O80 的 lid_hall 为 dw_gpio0 10，table_hall 为 dw_gpio0 4。[XringHallPogo.cpp](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringPogo/XringHallPogo.cpp#L34-L42) 和 [XringKbdPogoCore.h](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringKeyboard/XringKbdPogoCore.h#L85-L92) 均将两者反向命名。早期探测代码的 IRQ、Sleep 与后者也不一致。新版区分 PAD 编号和 GPIO 槽号。O80 的 IRQ、状态、复位、睡眠按 DTS 分别为 dw_gpio1 位 18、25、24、19，LS_EN 为 dw_gpio3 位 7。只作源码差异记录，禁止自动选用。
- [NanosicCore.h](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringPogo/NanosicCore.h) 给出 66 字节默认帧和 Tip、TouchValid 同时成立的规则。[XringHallPogoWave35.cpp](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringKeyboard/XringHallPogoWave35.cpp#L1459-L1475) 读取 68 字节，[o1pogo.c](https://github.com/ayyy7128/O1-WoA-Drivers/blob/b3fec281e2fbdb24ae8d24b7b5734ba7933235fc/drivers/pogo_keyboard_violin/o1pogo.c#L317-L409) 明确以 68 字节 RX 帧解析，输入触控板包长 27，输出增补为 29。Windows 路径会补齐有效位，本地原型只接受本来就具备 Tip 和 Valid 的触点。
- JinghuPogo.c 与 tools/input_pogo.py 独立验证严格 RX68 子集。仅允许合成回放，明确姿态开启后还要有连接、供电和无针脚故障状态。处理六键、修饰键、两路 Consumer Usage、相对鼠标与三指触控板，按前后快照差分生成按下、移动和抬起。触控板范围暂按同芯片协议 3683×2175 上限，O80 overlay 的边缘区边界 3684×2176 尚需核实。未知厂商包、重复报告、非法坐标及截断数据丢弃整批并清空状态。闭盖、睡眠、断开和传输故障立即释放，恢复须重新确认连接。[回放结果](../reports/input/pogo.json) 不含真实击键。没有实现固件传输、认证、总线访问、上电或背光控制。

## 源码与验收边界

本次仅静态阅读接口，独立实现解析与测试。所锁 jinghu-linux 与 O1-WoA-Drivers 的根许可证为 MIT，Mu-XringO1 与 UniXNU-xring-o1-common 为 BSD-2-Clause-Patent。MiCode 主 overlay 文件头为 GPL-2.0+ OR MIT，显示 overlay 和三份面板文件头为 GPL-2.0+。没有移入上游驱动、固件、命令表和硬件操作代码。

后续最少需要同次启动且脱敏的版本与 GOP、EFI、LiveFDT，实际面板 ID 和退出 Boot Services 前后的刷新观测。输入侧只需独立标注接口的空闲及预先约定位置测试帧、键盘盖型号与非文字测试键状态，避免可识别击键和设备标识。采集或运行设备端代码需另行授权。
