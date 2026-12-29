# O80 GT7997F 同机型解析对照

**结论**　保留本地矩阵解码和整帧检查。同名仓库提供了可在主机验证的坐标解析器，能帮助区分手指、笔和悬停。它的 THP 路径交付原始字节，仍需独立核对主体和采样表示。O80 在 26C62 下使用哪种固件、模式和坐标单位均未知。没有确认 Darwin 能收到触点。

[回放摘要](../reports/goodix-delta/summary.md) · [逐帧结果](../reports/goodix-delta/summary.json) · [主机对照与来源](../reports/goodix-delta/native.md) · [源码摘要与计数](../reports/goodix-delta/native.json) · [已有输入驱动](input.md) · [桌面回放](desk-replay.md)

## 可重复检查

在工程根目录运行。前两条只用 Python 标准库和本地源文件，可在没有 refs 的副本上重算。第三条需要已锁定的公开文本、补充来源记录和主机 C11 编译器。任一核对失败时会阻断验证。工具没有下载入口。

```powershell
python -B -m unittest discover -s tests -p "test_goodix_delta*.py"
python -B tools/goodix_delta.py
python -B tools/goodix_delta_native.py
```

[主机检查程序](../tools/goodix_delta_native.py) 使用两个分离的动态库。一个包含本工程的 [JinghuRaw.c](../drivers/input/JinghuRaw.c)、[JinghuThp.c](../drivers/input/JinghuThp.c) 和 [JinghuHid.c](../drivers/input/JinghuHid.c)。另一个使用已审阅的 MIT 文件 `jh_frame.c`、`jh_info.c`、两个头文件和本地内存替身。[来源核对](../tools/goodix_delta_sources.py) 固定同名仓库版本 `8fd49e15`，检查 SHA-256、补充文件的 Git 对象编号及 22 处文本位置。仅在 `build/goodix-delta` 内制作私有编译副本，附带原许可证。没有编译上游传输实现、执行上游脚本、读取固件或向任何设备发送数据。

## 哪一层接收什么

| 输入表示 | 解析条件 | 本轮发现 |
|---|---|---|
| 独立坐标快照 | 8 字节头。零触点只需头，手指按每个 8 字节，笔或悬停固定 16 字节。非空主体另有 2 字节校验 | 同名仓库能解释缓冲区前缀。本地严格模式要求恰好一个完整快照 |
| 原始 THP 头 | 16 字节，检查状态位、头校验和与 16 至 9100 字节的声明长度 | 两次读到相同头只能说明头相同。第二次的主体仍可能损坏 |
| Linux 的 `thp_frame` 字段 | 按既有契约接受 9100 字节，从字段起点加 186 提取矩阵 | 字段外的结构、整槽或整条总线记录均不能套用这个偏移 |
| WoA 整帧 | 核对实际长度、头与主体校验和、TLV 边界和唯一的矩阵块。上限 9600 字节，时序回放另查连续性 | 7954 字节合成帧能同时通过 THP 头和整帧检查。翻转主体校验字后只有头能通过。9200 字节合成帧只通过这里的 WoA 解析 |

[独立接收模型](../tools/goodix_delta.py) 强制指定表示。一段 16 字节合成数据可以同时满足 THP 头和零触点坐标前缀。完整的零触点快照只有 8 字节，本地严格模式拒绝这种歧义。不能据长度或单个状态位自动切换。对同名仓库的 [原始视图代码](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/drivers/Goodix/jh_info.c#L69-L103) 用六组内存替身核对了未知模式、相同视图、主体受损、两次头不同和两类截断。

控制器说明块中的五张可变表分别至多容纳 5、10、10、10、8 项。按表长向后定位，避免假设固定偏移。尾部模型为 124 字节、18 字节与 2 字节校验。即使同时出现原始帧和坐标信息，当前模式也保持未知。[同名仓库解析声明](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/drivers/Goodix/jh_info.c#L17-L53)

## 坐标与旋转

[MiCode O80 设备树](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_overlay.dtso#L426-L467) 与 [同名仓库的候选设备树](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/dts/jinghu.dts#L16-L35) 都列出 21360×32000、宽度上限 255、压力上限 8192 和 10 倍系数。候选设备树的 SPI 父节点和触控子节点均禁用。这里没有启用控制器，也没有引入新的板级参数。

[MiCode 手指解包](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xiaomi-modules/touch_driver/o80/goodix_brl_hw.c#L1258-L1274) 从每点加 2 和加 4 字节处读出小端坐标。[上报函数](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xiaomi-modules/touch_driver/o80/goodix_ts_core.c#L1496-L1549) 在原始模式下提前返回，在手指坐标路径里乘以精度系数。[同名仓库坐标换算](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/drivers/Goodix/jh_frame.c#L131-L155) 先除以 10。观察到 Android 事件范围不能确定线上字段使用的单位。

假设合成坐标以十分之一像素表示，横屏基准先取 Y 对应桌面 X，再将 X 反向作为桌面 Y。两边顺时针角度对应如下。

| 本地横屏起点 | 同名仓库竖屏起点 | 桌面大小 |
|---:|---:|---|
| 0° | 270° | 3200×2136 |
| 90° | 0° | 2136×3200 |
| 180° | 90° | 3200×2136 |
| 270° | 180° | 2136×3200 |

同一对合成数值 `[1200, 2400]` 按像素可落在 `[2400, 935]`，按十分之一像素可落在 `[240, 2015]`，都没有越界。没有同轮坐标证据时禁用自动单位推断。

## 手指与笔切换

[坐标样例](../fixtures/goodix-delta/points.json) 覆盖十指、重排、抬起、悬停、压力、正负倾角和按键。合成手指槽 0 至 9 用临时逻辑编号 1 至 10 表示。保留报告宽度，矩阵面积由独立分割算法得到。比较单点位置时逐点重新初始化，不假定两种多点跟踪算法会分配相同编号。

本地严格模式只接收样例覆盖的手指标记 2，宽度上限取设备树声明。对照兼容模式允许同名仓库解码的其他非笔标记及更宽的字段值。前者是测试约束，不能用来判定真实控制器只返回一种手指标记。

[MiCode 切换逻辑](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xiaomi-modules/touch_driver/o80/goodix_brl_hw.c#L1386-L1409) 在手指和笔相互切换时先释放旧工具。新工具可能要等下一次采样才上报。同名仓库按相邻快照计算变化。样例第 5 帧里，快照已出现悬停，MiCode 坐标分支仅报告释放旧手指。笔坐标走独立分支，倾角在 MiCode 内按有符号整数除 100 并向零截断。保留原始倾角进行对照，未生成系统笔事件。

## 结果与待核对项

- [24 项回归](../tests/test_goodix_delta.py) 包含 256 组短工具序列。合成坐标检查覆盖 213,440 项单轴及 15,504 个网格和方向组合。
- 直接比较两个 C 库时，本地两种表示共解出 7,752 个合成矩阵，与 3,876 个坐标快照逐点比对。四种方向合计 31,008 项，其中 20,672 项一致，10,336 项相差 1 像素。该差异仅适用于均匀网格的取整模型，无法推断面板触控精度。
- 公开头文件中的 `0x658BD1E7`、`0x658CE230` 与 [同名仓库样例](https://github.com/yanghoalin/UniXNU-jinghu/blob/8fd49e15ecb4f781c9b8ce299a19310d1e54d314/fixtures/goodix.json) 的 `0x69236bc0`、`0x69236c12` 不重合。旧字段解释为 I²C，与设备树 SPI 标签存在冲突。没有选择任何配置，实际配置编号保持空值。
- 仍需同次启动的脱敏证据确认面板版本、控制器身份、实际模式、配置编号、字段边界和坐标单位。矩阵路径还需无触碰基线、四角及中心定位、十指和笔切换记录。显示扫描、系统输入与应用接收分别验收。没有实机测试、刷机或修改设备。
