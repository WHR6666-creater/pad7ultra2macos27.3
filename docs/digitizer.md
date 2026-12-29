# O80 多指 HID 报告与描述符

屏幕和键盘盖触控板现在各有一份独立的 HID Report Descriptor、最大接触数特性报告和输入报告编解码器。[C 接口](../drivers/input/JinghuDigitizer.h) 接收既有逻辑状态，只写调用者提供的内存。没有注册设备、发送系统输入、读取外设或执行手势。macOS 27.3 / 26C62 的 IOHID 接收、真实坐标校准与手势支持均未验证。

[主机回放摘要](../reports/digitizer/summary.md) · [描述符原始字节和逐字段偏移](../reports/digitizer/summary.json) · [C 对照结果](../reports/digitizer/native.md) · [源文件摘要与计数](../reports/digitizer/native.json) · [已有输入路径](input.md) · [桌面时序](desk-replay.md)

## 格式依据

[USB HID 1.11 第 6.2.2 节](https://www.usb.org/sites/default/files/documents/hid1_11.pdf#page=35) 和[第 8 节](https://www.usb.org/sites/default/files/documents/hid1_11.pdf#page=65) 定义短项、局部与全局状态、报告编号及按位排列。触屏、触控板、手指、压力和接触数据采用 [USB HID Usage Tables 1.7 第 16 章](https://usb.org/sites/default/files/hut1_7.pdf#page=170)。[第 16.5 与 16.6 节](https://usb.org/sites/default/files/hut1_7.pdf#page=181) 说明扫描时间和接触标识的生命周期。扫描时间单位为 100 微秒。

本地设计参考[公开的并行及混合分包说明](https://learn.microsoft.com/en-us/windows-hardware/design/component-guidelines/selecting-packet-reporting-modes-in-multitouch-devices)和[抬起坐标、最大接触数约束](https://learn.microsoft.com/en-us/windows-hardware/design/component-guidelines/touchscreen-required-hid-top-level-collections)。这些资料只是设计依据。描述符中的编号、位宽和分组由本工程选择，未复用厂商私有传输协议，也未经 Windows 或 Apple 认证。

| 属性 | GT7997F 屏幕 | WN8030 触控板 |
|---|---:|---:|
| Digitizers 用途 | Touch Screen 0x04 | Touch Pad 0x05 |
| 描述符长度 | 283 字节 | 248 字节 |
| 输入报告编号 | 1 | 3 |
| 最大接触数特性编号 | 2 | 4 |
| 特性报告总长度 | 2 字节 | 2 字节 |
| 同时接触上限 | 10 | 3 |
| 每份报告槽位 | 5 | 3 |
| 输入报告总长，含编号 | 29 字节 | 26 字节 |

两条路径的首字节都是报告编号。下一字节为本组记录总数，包含抬起。再后两个字节为小端扫描时标，同组内共用。扫描时标取相对计数的低 16 位，可以回绕。调用者另给递增样本号，不根据计时值猜测先后。报告编号和时标都属于报告内容，C 容器中的长度和分包条数属于主机边界信息。

- **屏幕**　每槽 5 字节。最低位表示接触，随后 5 位保留既有 ID 1 至 20，最高 2 位补零。余下为小端无符号 X 和 Y，各 16 位。20 个编号允许一轮中旧指抬起且新指获得其他编号，同时接触上限仍为 10。
- **触控板**　时标后有一个按键字节，低两位分别表示两个按键，其余补零。每槽 7 字节，依次为接触位及 7 个零位、8 位 ID、连续的 12 位 X 与 12 位 Y、16 位原始压力字段。允许编号 0 和 255，X、Y 上限分别为 3683、2175。按既有解码保留压力数值，没有推断物理单位。零号指在原点抬起时槽内容可能全零，仍由记录总数确定槽是否有效。

[板级输入核心](../drivers/input/JinghuDigitizer.c) 以[已有屏幕逻辑报告](../drivers/input/JinghuHid.h)为坐标依据。0°、90°、180°、270° 旋转均在 [JinghuThp](../drivers/input/JinghuThp.c) 完成，随后 [JinghuHid](../drivers/input/JinghuHid.c) 依相应宽高映射至 0 至 65535。这里只做编码，避免重复旋转。键盘盖沿用 [JinghuPogo](../drivers/input/JinghuPogo.c) 的独立坐标，未把触控板误映射为显示器绝对位置。

[O80 P1](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/panel/dsi_panel_o80_42_02_0a_p1_dualdsi_dsc_cmd.dtsi#L37-L38)、[P2](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/panel/dsi_panel_o80_42_02_0a_p2_dualdsi_dsc_cmd.dtsi#L36-L37)、[P3](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/panel/dsi_panel_o80_42_02_0a_p3_dualdsi_dsc_cmd.dtsi#L38-L39) 均列有面板原始尺寸字段 2950 和 1974。这些显示字段尚不能确定触控有效区、单位及边缘校准，描述符未填物理长度。真实主机可能要求补齐这些参数。

## 多指更替、丢包和释放

1. 前一轮的每个屏幕编号，在下一轮都须继续接触或明确抬起，抬起点沿用最后坐标。新编号须为按下。编码器拒绝重复编号、倒序号、伪造的保持或移动状态、漏报抬起及坐标越界。触控板根据前后快照补出离开的编号，压力清零。断连或合盖后的空快照会释放旧触点和按键。
2. 单组最多记录屏幕 10 条或触控板 3 条。屏幕超过 5 条时使用第二包，首包给组内总数，续包给 0。未用槽及保留位清零。组内先按 ID 升序列出抬起，再按 ID 升序列出仍在接触的点。排序规则只约束本工程的格式。
3. 假如一次扫描中十指全部替换，逻辑层有 10 条抬起和 10 条新接触。离线容器分两组表达，第一组释放旧编号并保留仍在的手指，第二组列出完整的新快照。两组共用原始扫描时标，最多四包，不增加虚构的第二个采样时刻。实际主机可能合并相同时标，需单独核对这一设计。
4. 解码检查编号、报告长度、组内计数、标识唯一性、填充、压力、时标、续包次序与两组间保留触点的一致性。单独一组完整的抬起记录也是合法报告。整个第二组丢失时，单靠这些字节无法确认缺失。离线复核另用原始逻辑快照对照，发现这类漏组。未假设 HID 报告自带完整性校验。

## 使用与复算

五个公开入口均为 C 函数，头文件支持 C++ 调用。描述符与特性接口以空指针和零容量查询长度，小缓冲区返回零且不部分写入。每条来源流使用独立清零的状态。屏幕、触控板编码和解码成功返回 1，失败返回 0 并清空输出，编码失败保留原先状态。参数间不能重叠。输入报告和逻辑状态只在内存中比较。

```powershell
python -B -m unittest discover -s tests -p "test_digitizer*.py"
python -B tools/digitizer.py
python -B tools/digitizer_native.py
```

前两条只依赖 Python 标准库及已有工程文件。最后一条在独立临时目录中使用主机 C11 编译器和 clang-tidy。仅加载本次生成的主机测试库。[主机模块](../tools/digitizer_native.py) 还提供 `run(lib)`，整板测试可以直接传入自己的库。arm64 和 arm64e Apple 目标只做静态检查。

[独立描述符解析器](../tools/digitizer_descriptor.py) 在短项层解析集合、位偏移、逻辑范围、单位和报告编号，再用算出的字段位置提取报告。它有意只接受这里使用的 HID 子集。[回放器](../tools/digitizer.py) 以生成的稀疏矩阵与[既有键盘盖合成记录](../fixtures/input/pogo-synthetic.json)为起点。模拟时标只用于验证回绕和分片，不能据此判断实际输入频率。

[28 项回归](../tests/test_digitizer.py) 在原目录和不含 refs 的独立副本中均通过。433 份样本共核对 952 份输入报告和 3514 条接触记录。3720 个报文变体中，1930 个按结构拒绝，1790 个仍能解释为合法字段。非法状态另有 35 次拒绝，均保留先前状态。独立副本重新编译后的四份报告按字节一致。
