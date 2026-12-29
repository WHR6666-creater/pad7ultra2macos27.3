# Jinghu 实机验收与功耗记录

输入为 template，共 33 项。所有项目均待实机核验。
目标为 O80 12 GB + 512 GB 原生 macOS 27.3 正式版 26C62。下表仅列验收标准，未执行设备、账户或网络操作。

| 项目 | 待核内容 | 等级 | 阻断原因 |
| --- | --- | --- | --- |
| uefi_handoff | 同一轮启动的 LiveFDT、EFI map 与最终交接记录可对应，运行时与保留区未重用 | planned | no_device_evidence |
| cpu | 核对冷启动与再次进入系统的 CPU 拓扑及在线状态 | planned | no_device_evidence |
| gic | 独立记录中断分发及各核事件，确认无中断风暴 | planned | no_device_evidence |
| timer | 核对计时器和单调时钟，测量前后无逆跳 | planned | no_device_evidence |
| logs | 早期日志可连续关联到 XNU，导出只保留脱敏副本 | planned | no_device_evidence |
| ufs_read_only | 只核对授权的只读样本摘要，保留无写请求的证据 | planned | no_device_evidence |
| native_xnu | O80 直接启动 ARM64 XNU，构建为 macOS 27.3 / 26C62 | planned | no_device_evidence |
| memory_stability | 比对保留区、接管页与重复冷启动及负载记录，核查无别名、越界或异常复位 | planned | no_device_evidence |
| memory_10gib | 稳定性成立后，XNU 实际接管量至少 10 GiB，运行期空闲量另记 | planned | no_device_evidence |
| memory_11gib | 稳定性成立后，XNU 实际接管量至少 11 GiB，运行期空闲量另记 | planned | no_device_evidence |
| gop | 全屏色块与边缘可见，亮屏稳定，记录像素格式、步幅、物理方向 | planned | no_device_evidence |
| oled_native | 显示链路确认 OLED 3200×2136，四角与色序正确 | planned | no_device_evidence |
| windowserver | WindowServer 进入本机桌面，前后台切换可重复 | planned | no_device_evidence |
| touch_goodix | GT7997F 经 HID 输出双触点、边缘、抬起与旋转，核对重复触点 | planned | no_device_evidence |
| pogo_keyboard | 键盘盖连接、断开、重连与中文输入均有事件 | planned | no_device_evidence |
| wifi_mt6639 | MT6639 无线连接、传输与重连，记录脱敏丢包统计 | planned | no_device_evidence |
| bluetooth_keyboard | 蓝牙键盘可重连，连续输入与修饰键释放正确 | planned | no_device_evidence |
| bluetooth_mouse | 蓝牙鼠标重连后指针、滚轮及按键无卡滞 | planned | no_device_evidence |
| g925_metal | G925 提交、完成及呈现证据能对应，单独核对 WindowServer 硬件合成 | planned | no_device_evidence |
| display_120hz | 稳定显示后用扫描输出或硬件 VSYNC 时间序列核对 120 Hz，排除触摸采样与软件计时 | planned | no_device_evidence |
| audio | 本地播放、静音及音量恢复无异常，记录实际输出路径 | planned | no_device_evidence |
| deep_sleep | 区分熄屏与深睡，记录电源状态和睡眠前后电量 | planned | no_device_evidence |
| wake | 多次唤醒后分别核对画面、输入、网络与时钟恢复 | planned | no_device_evidence |
| word_zh_input | Word 中文组合输入、选词、标点与段落编辑无错位 | planned | no_device_evidence |
| word_save | 本地测试副本保存并重开，核对中文、字体及分页 | planned | no_device_evidence |
| pdf_zoom | 论文 PDF 连续缩放、翻页与返回原页，检查文字和图像 | planned | no_device_evidence |
| chatgpt_login | ChatGPT 桌面版独立核对授权登录及重启后的会话状态 | planned | no_device_evidence |
| chatgpt_message | ChatGPT 桌面版单独核对测试消息的发送与接收，不保留内容 | planned | no_device_evidence |
| codex_cli | Codex CLI 在隔离示例目录核对本地工作与退出状态 | planned | no_device_evidence |
| codex_desktop | Codex 桌面版可打开本地示例工程和任务视图 | planned | no_device_evidence |
| computer_use | 单独核对跨应用授权、可见操作范围及撤销后的拒绝结果 | planned | no_device_evidence |
| clash_system_proxy | Clash Verge Rev 单独核对系统代理生效与恢复记录 | planned | no_device_evidence |
| clash_tun | Clash Verge Rev 单独核对 TUN 路由、DNS 和关闭后的恢复记录 | planned | no_device_evidence |

## 充电观测

华为 HW-200500C02 的 USB-C 最低兼容要求为固定 PD、PPS 中至少一种稳定充电。两种协议的 65 W（20 V × 3.25 A）均可作为快充目标，另核 20 V × 3 A。12 V × 5 A 超出这两种协议的公开档位。充电器端声明、实际协商、USB 读数和电池端分别验收。

分别保留厂商标称值、输入端电压与电流乘积、电池端有符号功率。不得以标称值补录实际功率。保留原厂温控与保护。

### 小米原装 120 W

| UTC | 型号 | 端口 | 线材 | 协议 | 档位 | 输入 V | 输入 A | 输入 W | 电池 W | 电池温度 °C | 电量 % |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| unknown | unknown | unknown | unknown | unknown | unknown | unknown | unknown | unknown | unknown | unknown | unknown |

### 华为 100 W 融合口全能充 USB-A

| UTC | 型号 | 端口 | 线材 | 协议 | 档位 | 输入 V | 输入 A | 输入 W | 电池 W | 电池温度 °C | 电量 % |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| unknown | unknown | USB-A | unknown | unknown | unknown | unknown | unknown | unknown | unknown | unknown | unknown |

### 华为 100 W 融合口全能充 USB-C

| UTC | 型号 | 端口 | 线材 | 协议 | 档位 | 输入 V | 输入 A | 输入 W | 电池 W | 电池温度 °C | 电量 % |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| unknown | unknown | USB-C | unknown | unknown | unknown | unknown | unknown | unknown | unknown | unknown | unknown |
