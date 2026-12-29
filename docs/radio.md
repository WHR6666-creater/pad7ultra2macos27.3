# MT6639 双无线离线仲裁

`drivers/radio/mt6639.py` 是独立编写的 Python 状态机。仅接受 O80、26C62、synthetic 的合成记录。没有寄存器、固件、设备或联网接口。Wi-Fi 与蓝牙的实机验收仍为 planned。

## 依据与边界

| 锁定来源 | 文件与标识 | 采用范围 |
| --- | --- | --- |
| MiCode/Xiaomi_Kernel_OpenSource · `0b426219a9a24b56c1593ebc84edb8a3f3b897b0` | `xring-dts/O1/overlay/product/pad/pad_o80/o80_pad_wifi_overlay.dtsi` 的 wifi、connv3、wifi_page_pool 及同目录 `o80_pad_bt_overlay.dtsi` 的 bt | O80 存在分开的复位和唤醒信号、共享电源与低频时钟线索。蓝牙声明 12 Mbaud。未推导寄存器值或实际时序。 |
| 同一 MiCode 提交 | `xring-dts/O1/soc/O1_reserved_memory.dtsi` 的 wifi_mcu_emi、wifi_mem、wifi_page_pool_mem | 前两块声明 no-map，第三块带 reusable。声明大小分别为 12、27、84 MiB，动态分配和生命周期待核。不能直接回收或把三者等同于模型的三个 DMA 角色。 |
| liang1228/UniXNU-xring-o1-common · `42939304126d8d211d0a5f234c2f0ec7cd6487be` | `drivers/XringBt/XringConnv3ArbiterCore.h` 的 xr_connv3_wifi_boot_ready、xr_connv3_bt_power_off，`XringBtUart.cpp` 的 violin_knob_bt_baud | 参考 O81A 的共启互斥，Wi-Fi 就绪前不允许蓝牙加入。该驱动默认 4 Mbaud，可选 12 Mbaud。仅借鉴所有权边界，未移入恢复脉冲或超时放行。 |
| 同一 O1 提交 | `drivers/XringWifi/XringPcie.cpp` 的 wifiSplitDma、wifiEmiDesc 与 `XringMt6639Core.h` 的 mt6639_tx0_reclaim | 分开模拟描述符、载荷与 MCU EMI。提交、完成及 CPU 可见性各有条件，地址转换需单独证明。 |
| ayyy7128/O1-WoA-Drivers · `b3fec281e2fbdb24ae8d24b7b5734ba7933235fc` | `README.md` 的 XRNG6639、XRNG663B | 作者报告双无线共启防撞与 UART3 3 Mbps。与 DTS 和 O81A 候选的速率存在差异，工作阶段也可能不同。保留未知状态，待同一固件的实际协商证据。 |

两份 O80 overlay 标注 GPL-2.0+，O1 公共仓库根许可 BSD-2-Clause-Patent，WoA 根许可 MIT。只阅读上述源码和文档，没有执行或并入上游代码。提交及摘要以工程 `repo-lock.json` 为准。

## 可重复检查

```powershell
python tools/radio_replay.py
python -m unittest discover -s tests -p "test_radio*.py" -v
```

重放输入 `fixtures/radio/dual.json`，输出 `reports/radio/replay.json` 和同名 Markdown。18 个事件含 4 个预期拒绝，均与夹具一致。11 项单元测试通过，失败和跳过均为 0。

- 同一把锁串行化所有事件，客户端以票号持有共享电源与时钟。ready 确认前阻止另一客户端进入。蓝牙单独冷启动、另一端在线时复位、蓝牙占用时释放 Wi-Fi 都予以拒绝。
- 合成租约必须明确独占，物理地址与 PCI 总线地址分别检查重叠、范围和溢出，拒绝 Bank2。夹具中的地址、容量和 proofs 仅用于测试。状态机只允许一个在途事务，超时保留占用并转入隔离状态，旧票号不能归还新的缓冲区。
- 休眠前要求无在途 DMA、双方已具备唤醒条件且固件确认接管。唤醒若与入睡确认并发，优先转入恢复。恢复必须确认主机所有权及链路。模型未证明真实供电、缓存一致性、UART 模式、深睡唤醒或 Darwin ABI。
