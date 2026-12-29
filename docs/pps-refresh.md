# 华为 HW-200500C02 的 PPS 周期维持复核

**同档重复协商可以沿用当前能力表。** 在同一次连接中，已有明确的 PPS 合同，能力、角色、线材及保护状态都没有变化时，后续 Request 可以直接引用上一次 Source_Capabilities 的相应 APDO。收到新能力表后，旧表失效。程序在这一步结束当前片段，后续交回[原有完整事务审计](pd-session.md)。

**O80 12+512 的实测结果仍为空。** 本次只判断已保存记录的内部一致性。没有发送消息、调节充电电流、更改保护、读取电表或连接设备。PPS 65 W、固定 PD 65 W、USB 端口实收和电池净充入分开记录。维持同一档位的证据不能证明连续实收 65 W。

[实机空表](../reports/pps-refresh/summary.md) · [合成事务](../reports/pps-refresh/synthetic/summary.md) · [逐项判读](../reports/pps-refresh/synthetic/summary.json) · [来源核对](../reports/pps-refresh/sources.md) · [来源摘要](../reports/pps-refresh/sources.json)

## 时间依据

本工具采用 USB Power Delivery Revision 3.0 Version 2.0 + ECNs 的这一版文字。消息头的版本编码无法确定完整规范版本。其他版本可能使用不同的定时起点，不能把以下数值直接当作本机固件参数。

- [第 6.6.19 节](https://e2e.ti.com/cfs-file/__key/communityserver-discussions-components-files/138/USB_5F00_PD_5F00_R3_5F00_0-V2.0-20190829-_2B00_-ECNs-2020_2D00_02_2D00_07.pdf#page=198) 分别定义接收端和供电端的计时。在无其他业务、已建立 PPS 合同的前提下，接收端需要周期性请求。[表 6-61](https://e2e.ti.com/cfs-file/__key/communityserver-discussions-components-files/138/USB_5F00_PD_5F00_R3_5F00_0-V2.0-20190829-_2B00_-ECNs-2020_2D00_02_2D00_07.pdf#page=200) 中接收端 tPPSRequest 上限为 10 秒，供电端 tPPSTimeout 范围为 12 至 15 秒。
- [图 8-7 及后续步骤](https://e2e.ti.com/cfs-file/__key/communityserver-discussions-components-files/138/USB_5F00_PD_5F00_R3_5F00_0-V2.0-20190829-_2B00_-ECNs-2020_2D00_02_2D00_07.pdf#page=339) 展示当前 PPS 合同下的重复请求。成功路径含 Request、Accept 和 PS_RDY，中间没有新 Source_Capabilities。[接收端状态机](https://e2e.ti.com/cfs-file/__key/communityserver-discussions-components-files/138/USB_5F00_PD_5F00_R3_5F00_0-V2.0-20190829-_2B00_-ECNs-2020_2D00_02_2D00_07.pdf#page=501) 区分已有合同下的拒绝、等待和转入新供电状态。
- [USB-IF 合规测试 SRC3.8 至 SRC3.10](https://www.usb.org/sites/default/files/USB%20PD3%20CTS%20r1.4%20V5_OR.pdf#page=146) 有专门的测试端、GoodCRC 时标和复位观测条件。这里没有执行这些合规测试。
- 已核对 [Linux TCPM 保存能力表](https://github.com/torvalds/linux/blob/ec4bfec84a86f7dc056c3d44d7bf27e394e2c2d7/drivers/usb/typec/tcpm/tcpm.c#L3594-L3604)、[再次使用表中 APDO](https://github.com/torvalds/linux/blob/ec4bfec84a86f7dc056c3d44d7bf27e394e2c2d7/drivers/usb/typec/tcpm/tcpm.c#L4595-L4618) 和[就绪后的协商分支](https://github.com/torvalds/linux/blob/ec4bfec84a86f7dc056c3d44d7bf27e394e2c2d7/drivers/usb/typec/tcpm/tcpm.c#L7705-L7717)。所查源码没有给出足以独立确认上述周期的实现证据。
- TCPM 将 [Wait、Reject、Not_Supported](https://github.com/torvalds/linux/blob/ec4bfec84a86f7dc056c3d44d7bf27e394e2c2d7/drivers/usb/typec/tcpm/tcpm.c#L3850-L3880) 与 [Accept 后的过渡](https://github.com/torvalds/linux/blob/ec4bfec84a86f7dc056c3d44d7bf27e394e2c2d7/drivers/usb/typec/tcpm/tcpm.c#L3953-L3969) 分开处理。[PS_RDY 分支](https://github.com/torvalds/linux/blob/ec4bfec84a86f7dc056c3d44d7bf27e394e2c2d7/drivers/usb/typec/tcpm/tcpm.c#L3807-L3827) 还核对 VBUS。此处对 Not_Supported 的保守判读仅参照该提交。

## 怎样判断

| 记录 | 本工具保留的结论 |
|---|---|
| 请求对象与上次完全相同，编号按方向递增，随后有 Accept、PS_RDY、独立控制器状态 | 计一次同档再次确认。另列其中静默间隔符合参考上限的次数 |
| 相邻报文头字段、对象、编号和尝试序号相同 | 记作重传，保持原始起点，不增加维持次数 |
| Wait、Reject、Not_Supported | 本次尝试未建立新合同。独立状态应仍与上一档一致。待核对结果和已确认降档分开 |
| 仅有 Request，或只有 Accept，或仍缺独立状态 | 对应尝试停留在未完成阶段。没有自动补写 PS_RDY 或超时 |
| 新 PPS 档位已完成握手并与控制器状态一致 | 比较前后名义功率，区分升档、降档及同功率换档 |
| 选中固定 PDO 后完成握手，控制器也显示固定 PD | 单独记退出 PPS。固定档可以与上一档功率相同，只有功率降低才计降档 |
| 新能力、其他业务、查询 PPS 状态、捕获缺口、复位、保护、角色丢失或断开 | 结束片段，拒收后续沿用旧能力表的记录。查询状态不计周期维持 |
| 已记录的等待响应超时或等待就绪超时 | 只在对应阶段接受该终止原因。缺包或长时间沉默无法证明真实超时、退到 5 V 或保护动作 |

接收端的 `sink_quiet` 从使接收端进入 Ready 的接收报文末位计至下一次 Request 起始，在此受限片段中采用 PS_RDY 或负响应的接收末位。另列两次 Request 起点之差，二者不能混用。相邻重传不推迟原始时标。此值用于提示静默间隔，无法还原控制器内部计时器真正到期的时刻。

供电端仅在有独立的 `source_ready_rx_eop_ns`、此后保持静默且观察到由供电端发起的硬复位时才比较供电端间隔。缺少该时标时保留未知。即使间隔落在 12 至 15 秒，也不能确定硬复位原因。工具不调整任何固件参数。

两端的时间精度以每个时标的最大绝对误差 `uncertainty_ns` 表示。将两倍误差计入间隔上下界。跨边界时标为不确定，精度未知时只列原始间隔。没有估算发送响应、供电过渡或保护策略的额外时限。

## 重算与输入边界

```powershell
python -B -m unittest discover -s tests -p "test_pps_refresh*.py"
python -B tools/pps_refresh.py
python -B tools/pps_refresh.py --synthetic
python -B tools/pps_refresh_sources.py
```

前面三条只用 Python 标准库、项目工具与既有样本。最后一条用已锁定的 Linux 文本比对 4 个文件摘要、Git 对象编号和 30 个源码位置。USB PD 文档为人工查阅，未将其 PDF 加入本地锁。

[复核程序](../tools/pps_refresh.py) 的 `--input` 参数只接受事先导出的脱敏 JSON。自定义输入默认写入 `reports/private/pps-refresh`。文件上限 2 MiB，补充事件最多 4096 条。顶层字段由 `blank()` 和 `HEADER` 定义。只有完整连续记录可以沿用已确认的能力表。出现缺口时用终止事件分段。

1. `anchor` 是完整的原有 PD 会话前缀，最后两条依次为 PPS 的完整协商与匹配状态。其 `end_ns` 表示 PS_RDY 接收末位。线材、5 A 电标、PDP 及能力表沿用同一轮证据。超过 3 A 仍须满足已保存的 5 A 线材条件。标有功率限制的 APDO 缺少 PDP 时阻断。
2. `events` 沿用同一 capture_id、stream 和连续序号，绑定整个前缀的 SHA-256。时间使用含挂起时间的相对纳秒。每次新请求递增 `attempt`，两个方向的三位消息编号分别回绕。只接受已经解码的标准 SOP 消息字段，不包含 CRC、线缆通信或扩展报文。
3. 记录中的请求对象来自已保存资料。成功响应需要同次独立的 VBUS 存在记录和控制器状态，负响应后的继续判读也需要状态。后者属于本工具的证据要求。状态记录的 `receipt_sha256` 对当次归一化报文数组计算，包含相邻重传。摘要按排序键、无额外空白、ASCII JSON 序列化后计算。摘要能发现错配，不能证明日志真实。
4. [合成案例](../tools/pps_refresh_examples.py) 复用[既有会话](../fixtures/pd-session/synthetic.json)和[原有请求对象](../fixtures/power/pd-pps-points.json)，只添加测试时间、角色、编号、响应和控制器状态说明。未生成可传输的报文。报告不输出原始对象、固件摘要或捕获标识。

[30 项单测](../tests/test_pps_refresh.py) 覆盖 18 组既有模拟档位、3 A 线材拒绝 65 W、过期能力表、跨次拼接、编号回绕、重复、缺包、静默边界、供电端独立时标和失败后的旧报告替换。无 refs 的独立副本重算出相同的四份报告。对 O80 的实际验收还缺同次脱敏协商记录、独立控制器证据、USB 与电池端计量和跨次重复性。
