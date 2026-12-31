# Jinghu Meter · 原生 macOS 菜单栏

[源码](../tools/menubar/) · [主机构建记录](../tools/menubar/host.json) · [GitHub 参考文件](../tools/menubar/sources.lock.json) · [移植进度](../README.md)

用于小米 Pad 7 Ultra 的只读菜单栏程序。主配置为 16 GB + 1 TB，保留 12 GB + 512 GB。目标系统为 macOS 27.3 正式版 26C62。菜单通过 AppKit 的 [NSStatusBar](https://developer.apple.com/documentation/appkit/nsstatusbar) 创建。程序没有网页、常驻特权助手、网络上报或登录启动项。

**当前为 host-verified。** 已在 Linux 主机编译出 macOS ARM64 应用，复核包结构和模拟输入。尚未在 macOS 上启动 AppKit，也没有真实平板记录。XNU 当前在模拟器的 `read_random` 阶段停机。这个程序需要图形会话，无法用于启动平板或诊断桌面出现前的黑屏。

## 怎么读

下表展示四组**合成输入**。箭头表示电池电量流向。温度来自电池。

| 菜单栏示例 | 含义 |
|---|---|
| `O1 ↓ 4.6 W   31.4°` | 电池向外供电。示例电池为 7,700 mV、−600 mA，净放电 4.62 W |
| `O1 ↑ 9.2 W   31.4°` | 电池正在净充入。示例为 7,700 mV、+1,200 mA |
| `O1 · 0.0 W` | 驱动明确给出零电流。缺值和冲突单独处理 |
| `O1  — W` | 缺少可识别的电池、必要字段或一致读数 |

点击标题展开菜单。下级菜单把快速查看和详细信息分开。

| 位置 | 信息及限制 |
|---|---|
| 电池净功率 | 读数方向、近一分钟的放电均值与相对趋势。条形图每格是一次读取，自动缩放。接电仍净放电时标记“外接时放电” |
| 电池与供电 | 电量、温度、电压、有符号电流、循环次数、近一分钟采样峰值，以及本段连续放电时长、均值和累计 Wh。可以手动重新计时 |
| PD 请求 | 只在外接且驱动报告已建立合同时列出请求的 mV、mA。不能据此判定实际 USB 输入、协议稳定性、PPS 或 65 W 已达成 |
| CPU 和热状态 | 连续两次 Darwin 主机计数之差算出总 CPU 负载。系统热状态是系统报告的等级。没有 SoC 温度或单独的 CPU、GPU 瓦数 |
| 调度与屏幕 | T0/T1/T2 为驱动报告的档位。四簇 MHz 为参考目标，未读取硬件时钟。主屏显示模式 Hz 与应用帧率分别看待。背光百分比为驱动范围内的相对位置 |
| 可见内存 | 系统报告的物理内存和分别换算的活跃、不可换出、压缩存储页。不能相加推断空闲内存，也不能据此判断 Bank0、Bank2 是否可用 |
| 采样间隔 | 默认 10 秒，可选 5 或 30 秒。支持精简标题、暂停和继续。构建号偏离 26C62 时会标明。退出后清除统计和偏好 |

## 记录口径

1. 只认唯一的已安装 Xiaomi / O80_12000mAh 电池。一次读取使用同一份服务属性快照。有符号电流支持负整数和等价的 32 位无符号表示。电压乘以电流得到微瓦。`Amperage` 和 `InstantAmperage`在当前驱动中来自同一个样本，若两个字段相互矛盾就隐藏净瓦数。
2. 只有电池供电、会话可识别且数据连续时才累计。按上一个读数乘以实际经过的秒数积分。最近一分钟均值在窗口边界截断，每段至少累计 5 秒才显示平均数。连续一小时保持 4.62 W 的合成样本应累计 4.620 Wh。真实电流变化快于采样时会有误差。
3. 接电、换电池服务、暂停、修改间隔、休眠、熄屏或丢失必要读数会重置统计。若时间不前进或间隔超过设定值的两倍再加两秒，也会重新开始。程序只在内存中保留近期数值和本段积分。系统唤醒后重新采样。
4. “读取于”是程序读取驱动的时间。驱动可能复用旧值或使用回退估算，当前没有可验证的逐笔传感器时间戳。高频轮询无法增加底层采样精度。峰值只统计窗口内的实际读取，可能低于瞬时峰值。
5. 用于对比办公与视频时，可在同等亮度、刷新率、网络和供电条件下分别重新计时，比较相同任务长度下的平均 W 与累计 Wh。前台采样会随熄屏停止，不能拿来估算整夜待机或推断功耗墙。

## 为什么单独做只读版

同机型上游 [JinghuStatus.swift](https://github.com/ayyy7128/UniXNU-jinghu/blob/1bf28c2339140b5e8216fa2494ab1f90da44bc64/scripts/status/JinghuStatus.swift#L2507-L2571) 已有原生菜单栏和 `--menubar-only` 参数。该参数改变打开仪表盘的行为。上游还包含[输入设备控制](https://github.com/ayyy7128/UniXNU-jinghu/blob/1bf28c2339140b5e8216fa2494ab1f90da44bc64/scripts/status/JinghuStatus.swift#L182-L200)和[在线检查更新](https://github.com/ayyy7128/UniXNU-jinghu/blob/1bf28c2339140b5e8216fa2494ab1f90da44bc64/scripts/status/JinghuStatus.swift#L1182-L1204)功能，调度档位使用[预设值](https://github.com/ayyy7128/UniXNU-jinghu/blob/1bf28c2339140b5e8216fa2494ab1f90da44bc64/scripts/status/JinghuStatus.swift#L646-L662)展示。本工程只参考公开字段，单独编写菜单和数据解析，在 Linux 上直接构建。没有移入上游程序、驱动或控制代码。

- [电池字段](https://github.com/ayyy7128/UniXNU-jinghu/blob/1bf28c2339140b5e8216fa2494ab1f90da44bc64/drivers/JinghuPower/JinghuBattery.cpp#L1464-L1496)与[电池识别](https://github.com/ayyy7128/UniXNU-jinghu/blob/1bf28c2339140b5e8216fa2494ab1f90da44bc64/drivers/JinghuPower/JinghuBattery.cpp#L1867-L1872)给出电池类型和数据来源。`BatteryHealth` 在该版本固定为 `Good`，所以没有把它转成健康度，也不能靠它排查换电池或维修历史。
- [电池采样及供电判断](https://github.com/ayyy7128/UniXNU-jinghu/blob/1bf28c2339140b5e8216fa2494ab1f90da44bc64/drivers/JinghuPower/JinghuBattery.cpp#L1630-L1698)与[PD 字段](https://github.com/ayyy7128/UniXNU-jinghu/blob/1bf28c2339140b5e8216fa2494ab1f90da44bc64/drivers/JinghuPower/JinghuBattery.cpp#L1571-L1580)分别核对。程序不使用 `AdapterDetails` 计算瓦数。插电时系统本身仍会用电，电池端净充入功率与充电器输出存在差异。
- [诊断字段](https://github.com/ayyy7128/UniXNU-jinghu/blob/1bf28c2339140b5e8216fa2494ab1f90da44bc64/drivers/JinghuDisplay/JinghuDisplayPerf.cpp#L1105-L1115)提供档位。驱动的[常规路径](https://github.com/ayyy7128/UniXNU-jinghu/blob/1bf28c2339140b5e8216fa2494ab1f90da44bc64/drivers/JinghuDisplay/JinghuDisplayPerf.cpp#L424-L441)及[后续 GPU 请求路径](https://github.com/ayyy7128/UniXNU-jinghu/blob/1bf28c2339140b5e8216fa2494ab1f90da44bc64/drivers/JinghuDisplay/JinghuDisplayPerf.cpp#L1147-L1156)在 T1 分别出现 960 与 806 MHz。两者都不能证明瞬时 GPU 频率。屏幕模式由 [Core Graphics](https://developer.apple.com/documentation/coregraphics/cgdisplaymode/refreshrate) 查询。
- CPU、内存和热状态独立于电池服务。传感器接口缺失时保留其余可用项。应用不写入寄存器、调频、修改显示模式、切换协议或读取账号。程序仅对允许列出的服务属性作解释，不导出注册表、序列号、服务标识或历史日志。

## 复核与构建

在仓库根目录执行。第一项只需要 Python 标准库和已提交的主机记录。第二项运行包结构和防误判测试。

```console
python -B tools/menubar/verify_meter.py
python -B -m unittest discover -s tests -p test_jinghu_meter.py -v
```

本轮使用工程专用 Linux x86-64 环境、官方 Go 1.26.12、系统 C 编译器和 Python。唯一直接 Go 模块是 [purego v0.11.3](https://github.com/ebitengine/purego/tree/v0.11.3)，用于绑定 Objective-C 和系统接口。第一次取依赖需访问 Go 模块代理，后续构建设置 `GOPROXY=off`。无需下载 macOS 系统镜像或苹果 SDK。以下命令从仓库根目录进入模块。

```console
cd tools/menubar
go mod download
go mod verify
python3 -B verify_meter.py --build --product
python3 -B package_app.py --check
```

- `--build` 执行 Go 静态检查、模拟 C 接口、竞态检测、Darwin 测试编译及两次正式构建，复核后更新 [host.json](../tools/menubar/host.json)。本轮合计 14 个顶层测试和 1 个模糊测试入口。另用 `go test -parallel=2 -run=^$ -fuzz=FuzzO80Snapshot -fuzztime=30s .` 进行随机输入检查。最近一次执行 2,118,287 次，未发现失败。覆盖范围仅含 Linux 运行的代码，排除 macOS 专属入口与 AppKit。
- `--sources` 另行核验本地固定提交的五个上游文件，需要预先备有 [清单](../tools/menubar/sources.lock.json)所列内容。公开副本不带这些文件。默认离线验证会核对源码与构建记录，无法据此宣称重新运行了 Go 测试。
- 单独打包可以运行 `python3 -B package_app.py`。程序写入仓库内的 `build/menubar/JinghuMeter-0.1.0-macos-arm64.zip`。压缩包保留执行位，含应用及 MIT、Go、purego 许可文件。复核时检查架构、系统平台、入口、元数据、压缩包目录、权限、CRC 与摘要。构建记录中的最低系统版本是链接器标记，运行兼容范围待测。
- 本轮 [ZIP 文件摘要](../tools/menubar/host.json)为 `5a9fe45875ce0ece391d536b682b2fe9a05d946320f37b395d3c804053efcc11`。不同工具链和压缩库可能生成不同字节。
- 应用没有 Apple Developer ID 签名和公证。系统可能阻止打开。在可信的 macOS 测试环境中仍需要核对界面、菜单展开刷新、睡眠恢复、数据来源和能耗开销。保持系统安全设置。实机测试须另行授权。
