# MT6639 双无线与键鼠

**合成测试。真实 UART 速率、连接、键鼠及唤醒情况均未知。**

共 62 步，按预期拒绝 18 步，共释放 14 个按键、修饰键或鼠标按钮。没有运行设备命令。

| 步 | 事件 | 结果 | 阶段 | 共享占用 | DMA 票 | 按下 | 释放 |
|---:|---|---|---|---:|---:|---:|---:|
| 1 | start | bt.standalone_unproven | off | 0 | — | 0 | 0 |
| 2 | start | ok | active | 1 | — | 0 | 0 |
| 3 | start | start.busy | active | 1 | — | 0 | 0 |
| 4 | ready | ok | active | 1 | — | 0 | 0 |
| 5 | start | ok | active | 2 | — | 0 | 0 |
| 6 | hid_attach | power.transition | active | 2 | — | 0 | 0 |
| 7 | ready | ok | active | 2 | — | 0 | 0 |
| 8 | hid_attach | ok | active | 2 | — | 0 | 0 |
| 9 | hid_attach | ok | active | 2 | — | 0 | 0 |
| 10 | hid_report | ok | active | 2 | — | 4 | 0 |
| 11 | hid_report | ok | active | 2 | — | 0 | 0 |
| 12 | hid_report | ok | active | 2 | — | 2 | 0 |
| 13 | reset | reset.peer_active | active | 2 | — | 0 | 0 |
| 14 | submit | dma.length | active | 2 | — | 0 | 0 |
| 15 | submit | ok | active | 2 | 3 | 0 | 0 |
| 16 | quiesce | dma.busy | active | 2 | 3 | 0 | 0 |
| 17 | hid_report | ok | active | 2 | 3 | 0 | 0 |
| 18 | complete | stale.ticket | active | 2 | 3 | 0 | 0 |
| 19 | complete | dma.not_synchronized | active | 2 | 3 | 0 | 0 |
| 20 | complete | ok | active | 2 | — | 0 | 0 |
| 21 | hid_detach | ok | active | 2 | — | 0 | 4 |
| 22 | hid_attach | ok | active | 2 | — | 0 | 0 |
| 23 | hid_report | hid.stale | active | 2 | — | 0 | 0 |
| 24 | hid_report | ok | active | 2 | — | 1 | 0 |
| 25 | arm | ok | active | 2 | — | 0 | 0 |
| 26 | quiesce | wake.incomplete | active | 2 | — | 0 | 0 |
| 27 | arm | ok | active | 2 | — | 0 | 0 |
| 28 | quiesce | ok | quiescing | 2 | — | 0 | 3 |
| 29 | wake | ok | waking | 2 | — | 0 | 0 |
| 30 | sleep | sleep.raced | waking | 2 | — | 0 | 0 |
| 31 | resume | resume.unconfirmed | waking | 2 | — | 0 | 0 |
| 32 | resume | ok | active | 2 | — | 0 | 0 |
| 33 | hid_report | hid.stale | active | 2 | — | 0 | 0 |
| 34 | hid_attach | ok | active | 2 | — | 0 | 0 |
| 35 | hid_attach | ok | active | 2 | — | 0 | 0 |
| 36 | hid_report | ok | active | 2 | — | 2 | 0 |
| 37 | hid_report | ok | active | 2 | — | 1 | 0 |
| 38 | arm | ok | active | 2 | — | 0 | 0 |
| 39 | arm | ok | active | 2 | — | 0 | 0 |
| 40 | quiesce | ok | quiescing | 2 | — | 0 | 3 |
| 41 | sleep | ok | asleep | 2 | — | 0 | 0 |
| 42 | submit | power.transition | asleep | 2 | — | 0 | 0 |
| 43 | hid_report | power.transition | asleep | 2 | — | 0 | 0 |
| 44 | wake | ok | waking | 2 | — | 0 | 0 |
| 45 | resume | ok | active | 2 | — | 0 | 0 |
| 46 | stop | power.peer_active | active | 2 | — | 0 | 0 |
| 47 | stop | ok | active | 1 | — | 0 | 0 |
| 48 | stop | ok | off | 0 | — | 0 | 0 |
| 49 | start | ok | active | 1 | — | 0 | 0 |
| 50 | ready | stale.ticket | active | 1 | — | 0 | 0 |
| 51 | ready | ok | active | 1 | — | 0 | 0 |
| 52 | reset | ok | active | 1 | — | 0 | 0 |
| 53 | ready | ok | active | 1 | — | 0 | 0 |
| 54 | start | ok | active | 2 | — | 0 | 0 |
| 55 | ready | ok | active | 2 | — | 0 | 0 |
| 56 | hid_attach | ok | active | 2 | — | 0 | 0 |
| 57 | hid_attach | ok | active | 2 | — | 0 | 0 |
| 58 | hid_report | ok | active | 2 | — | 2 | 0 |
| 59 | hid_report | ok | active | 2 | — | 2 | 0 |
| 60 | submit | ok | active | 2 | 9 | 0 | 0 |
| 61 | timeout | ok | quarantined | 2 | 9 | 0 | 4 |
| 62 | complete | fault.latched | quarantined | 2 | 9 | 0 | 0 |
