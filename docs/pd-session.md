# 华为 HW-200500C02 同次协商与降档复核

[实机空表](../reports/pd-session/summary.md)中，O80 12+512 在原生 macOS 27.3 / 26C62 上实际可用的协议、65 W 协商、端口实收及电池充入功率均未知。充电验收目标保持 USB-C 固定 PD 或 PPS 中至少一种可以反复稳定充电。只读解析器不包含构造请求、发送消息、控制保护或调节电流的接口。

[既有兼容资料](charge.md)显示，固定 5 V 下，公开充电器资料为 3 A，O80 的静态接收项为 2 A，同板 Windows 参考上限为 3 A。三项交集是 5 V × 2 A。此值已复核[静态来源报告](../reports/power/evidence.json)，不代表用户设备实收 10 W。仅有 5 V 端口电压也不能据此认定建立了 PD。12 V 固定档的公开上限为 3 A，PPS 的公开上限为 3.25 A，12 V × 5 A 超出这两项资料支持的范围。

## 此次新增的连接核对

[Python 审计](../tools/pd_session.py) 复用 [SOP 记录解析](../tools/pd_capture.py)及[固定 PDO 和 PPS APDO 校验](../tools/pps_audit.py)。[C 会话层](../drivers/power/JinghuPdSession.c)调用既有 [jh_pd_capture](../drivers/power/JinghuPdCapture.c) 和 [jh_charge_event](../drivers/power/JinghuCharge.c)，把同一次插入中的多次协商、独立控制器状态、计量区间及退出串联。每次读入已有完整协商记录时，先校验原始对象和 Request 字段，再将能力、请求、接受和供电就绪依次放入持续存在的状态机。

1. 每轮只容纳一次插入，绑定充电器、USB-C 口、O80 和 26C62 身份，线材能力在整轮不变。实际超过 3 A 的档位仍需 5 A 电子标记证据。没有把测试用线材或假设 PDP 代入空表。
2. 每个 `exchange` 收到已保存的完整 Source_Capabilities、Request、Accept、PS_RDY 片段。线上消息 ID 分方向递增并按 8 回绕。允许完全相同的相邻重传，不增加代次。连续事务还检查协议版本与数据角色。捕获记录序号、报文编号和协商代次分开核对。
3. PS_RDY 后必须再有同代的独立 `status`，其中协议、电压和电流要与所选 PDO / APDO 和已保存 Request 一致。即使 20 V × 3.25 A 数字相同，固定 PD 与 PPS 也不能互换。没有独立状态时，只保留握手记录，不接收计量窗口。
4. `meter` 按本轮编号、当前代次和该段 SOP 字节摘要匹配。端口输入与有符号的电池端充放电是独立读数。拒绝重叠、跨代、早于状态确认、电池充入高于 USB 输入或端口均值高于所述协商上限的区间。超限时应复查时钟同步、仪表和其他供电路径，不能据此直接判定充电器故障。
5. 新能力表会结束旧档并清除旧计量。保护锁定跨复位保持，只有已存在的独立解除记录才允许下一次完整协商。断开、角色丢失、复位或超时都会清除旧证据。角色丢失和断开会终止本轮。发生结构或顺序错误后 C 会话进入终止状态，Python 拒绝整份输入并替换旧报告。

## 复算

在工程根目录运行。前三条只需 Python 标准库及项目现有文件。最后一条会在独立的 build/pd-session 内使用本机 C 编译器和 clang-tidy。

```text
python -B tools/pd_session.py
python -B tools/pd_session.py --input fixtures/pd-session/synthetic.json --out reports/pd-session/synthetic
python -B -m unittest discover -s tests -p "test_pd_session*.py" -v
python -B tools/pd_session_native.py
```

[单测](../tests/test_pd_session.py)共 23 项，在工程内和无 refs、无原报告、无预编译输出的独立副本均通过，失败和跳过均为 0。[C/Python 主机对照](../reports/pd-session/native.json)核查 30 个事件、6 次同轮协商、18 个独立协议点、2448 个报文变体和 156 个时序及计量变体。报文变体中 1892 个按预期拒绝，556 个仍符合结构和当前边界。变异后的字段仍可能处在容许范围，不代表内容可信。四个 C 模块在 arm64 和 arm64e 目标做了静态分析，未链接 Apple 内核或 SDK。

[合成会话](../fixtures/pd-session/synthetic.json)以[既有模拟记录](../fixtures/power/sop-synthetic.json)的对应 PDO 和 RDO 为基础，保持对象逐字一致。仅调整模拟消息编号以形成连续事务，并放入一次相同重传。计量时间和功率为独立人工测试值。[模拟报告](../reports/pd-session/synthetic/summary.md)及[逐事件统计](../reports/pd-session/synthetic/summary.json)仅用于回归。

| 模拟代次 | 对应场景 | 核对目标 |
|---|---|---|
| 1 | 固定 5 V × 2 A | 需要四阶段证据和状态记录，静态表不填入测量 |
| 2、3 | 固定 65 W、PPS 65 W | 同功率换协议，清除前一档读数 |
| 4、5 | PPS 60 W、PPS 36 W | 按真实声明的模拟电压电流识别两次降档 |
| 6 | 保护后复位、解除，回到固定 5 V × 2 A，随后超时、拔出 | 即使原始片段摘要和首轮相同，也拒绝先前代次的读数 |

## 文件约定和缺口

[空白输入](../fixtures/pd-session/blank.json)为版本 1。只有另行授权后才可提供实际脱敏记录，原始资料及报告保存在 Git 忽略的个人目录。指定自定义输入且未指定输出位置时写入 `reports/private/pd-session/`。每份最多 2 MiB、4096 个事件、一天的经过时间。记录使用含挂起时间的相对纳秒时钟，计量区间长度为整数毫秒。控制器状态和电表时间必须能与协商时钟对齐。程序只统计有记录的区间，不跨空档补值，另列未测时间、最长连续计量时长、端口均值、电池双向均值和净充入能量。

仅支持带新能力表的完整连续事务，未实现省略 Source_Capabilities 的后续请求、跨轮拼接、其他夹杂报文、动态角色交换、真实 PPS 保活、硬件异常恢复和 CRC 验证。规范化输入不含 CRC，摘要仅用于发现配对错误。记录中的保护解除和状态字段描述既有事实，不能更改实体设备。实际使用还缺 O80 同版接收策略、同根线材的可核证信息、独立控制器与双端电表记录、热保护和跨次插拔重复性证据。
