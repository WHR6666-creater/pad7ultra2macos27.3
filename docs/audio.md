# O80 音频拓扑与双声道离线回放

后续新增[八功放逻辑分槽和静音保护](oled-audio.md)，独立核验 480 帧消费和混合长度生产。以下为最初的双声道样本，保留其原始统计和证据边界。

本轮新增板级音频资料抽取和只读 PCM 回放。主机仅在内存中生成和统计合成脉冲，未打开扬声器或麦克风，没有播放、录音、加载 DSP 固件、写入硬件或修改设备。macOS 26C62 实机外放、录音、功耗和睡眠唤醒均待验证。

## 公开资料能确认的范围

[MiCode 的 O80 音频覆盖](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_audio_overlay.dtsi#L16-L465)有八个明确标为启用且绑定 jinghu 的功放节点。它们使用同一复位引用及电源引用，各自的中断引用不同。另有 cs47l92 和麦克风偏置设置。单看这份覆盖，无法确定编解码器最终状态、麦克风位置或功放实际路由。

| 芯片 | 前缀 | 对应 sound-channel |
|---|---|---|
| CS35L43 | WUL、WUR、WDL、WDR | 0、1、0、1 |
| CS35L45 | TUL、TUR、TDL、TDR | 2、3、2、3 |

每个编号出现两次，不能单独用作功放身份。八个功放节点也不意味着应用端需要八路 PCM。

[Linux 的 PipeWire 配置](https://github.com/ayyy7128/jinghu-linux/blob/592599bcb171bcc1840cb4dfe0aa0816c29fdad2/rootfs-overlay/etc/pipewire/pipewire.conf.d/50-jinghu-speaker.conf#L9-L55)对内置外放和麦克风都声明 48,000 Hz、S16LE、FL/FR 两路，每周期 960 帧、四周期缓冲。[Windows 的流参数](https://github.com/ayyy7128/O1-WoA-Drivers/blob/b3fec281e2fbdb24ae8d24b7b5734ba7933235fc/drivers/audio/o1audio_smartpa.h#L425-L451)也列出 48,000 Hz、双声道、16 位，数字音频接口声道数另由参数传入。[PortCls 头文件](https://github.com/ayyy7128/O1-WoA-Drivers/blob/b3fec281e2fbdb24ae8d24b7b5734ba7933235fc/drivers/audio/o1audio_portcls.h#L323-L341)给出音量与静音属性名称，无法据此推定板上实际增益。

有三项证据限制了后续适配。

- [Linux 初始化脚本](https://github.com/ayyy7128/jinghu-linux/blob/592599bcb171bcc1840cb4dfe0aa0816c29fdad2/rootfs-overlay/usr/local/bin/jinghu-audio-init.sh#L16-L52)尝试保持 ADSP 供电以规避关流崩溃，且允许部分命令失败。即使存在会话空闲设置，也不能推出 ADSP 已断电或待机功耗。项目没有执行该脚本。
- Linux 脚本注释与 [Windows README](https://github.com/ayyy7128/O1-WoA-Drivers/blob/b3fec281e2fbdb24ae8d24b7b5734ba7933235fc/README.md#L22)对两类功放的高低音分工恰好相反。[Windows 头文件](https://github.com/ayyy7128/O1-WoA-Drivers/blob/b3fec281e2fbdb24ae8d24b7b5734ba7933235fc/drivers/audio/o1audio_smartpa.h#L18-L22)还保留保护性静音注释。这里仅记录型号和前缀，物理分频、槽位、音量和功放使能均未设定。
- Windows 项目声明需要设备固件与校准资料。本模块没有获取这些文件，也没有把 Windows 或 Linux 运行结果计作 macOS 验证。

## 回放与结果

[样本](../fixtures/audio/replay.json)按交错小端 16 位有符号数组织，每帧 4 B，每周期 3,840 B / 20 ms，四周期 15,360 B / 80 ms。80 ms 是配置容量对应的时间，实际延迟未知。六周期样本共 5,760 帧。每个周期的左右脉冲分别位于第 19、643 帧，从 0 开始，符号和幅度不同。软件线性增益用 32,768 表示 1 倍，负数向零截断，不能换算成功放硬件档位。

| 周期 | 控制变化 | 软件有效增益 |
|---|---|---:|
| 1 | 初始音量 | 75% |
| 2 | 静音 | 0 |
| 3 | 取消静音，恢复原值 | 75% |
| 4 | 再次静音，静音中把目标音量改为 25% | 0 |
| 5 | 取消静音，恢复新值 | 25% |
| 6 | 主动将音量设为零 | 0 |

[独立 C 实现](../drivers/audio/JinghuPCM.c)和 [Python 模型](../tools/o80_audio.py)分别统计左右声道的首次脉冲位置、峰值、非零次数、带符号和、绝对值和与帧号加权和。样本峰值分别为 18,000 和 12,002，非零次数均为 3。只有两周期标记为静音，零音量单独处理。时钟仅用于合成时序校验，不能用于判断真实设备中断抖动。缺帧、格式冲突、时序错位、缺少完整结束事件等情况均拒绝返回部分结果。

## 离线复算

前两条命令无需上游源码。第三条核验旧锁及增量锁中的八份公开文本，第四条用 MSVC x64 编译本工程的统计代码。没有执行外部项目中的初始化脚本或驱动。

```powershell
python -B -X utf8 tools/o80_audio.py
python -B -X utf8 -m unittest discover -s tests -p 'test_o80_audio*.py' -v
python -B -X utf8 tools/o80_audio_sources.py
python -B -X utf8 tools/o80_audio_native.py
```

- [拓扑证据](../reports/audio/topology.json)记录源码链接、提交、哈希、芯片、前缀和冲突。
- [合成回放](../reports/audio/replay.json)对应 12 个独立 Python 测试。
- [MSVC 对照](../reports/audio/native.json)含 98 个有效场景和 33 个预期拒绝场景。每个场景都核对输入样本字节未改动。独立检查还覆盖两个 Apple ARM 编译目标，不包含 macOS SDK、链接或实机验证。
