# MT6639 双无线离线重放

仅接受合成事件，无硬件访问。结果为 host-verified。

| 事件 | 结果 | 阶段 | 共享占用 | DMA 票号 |
| --- | --- | --- | ---: | --- |
| start | ok | active | 1 | — |
| start | start.busy | active | 1 | — |
| ready | ok | active | 1 | — |
| start | ok | active | 2 | — |
| ready | ok | active | 2 | — |
| reset | reset.peer_active | active | 2 | — |
| submit | ok | active | 2 | 3 |
| quiesce | dma.busy | active | 2 | 3 |
| complete | ok | active | 2 | — |
| arm | ok | active | 2 | — |
| arm | ok | active | 2 | — |
| quiesce | ok | quiescing | 2 | — |
| sleep | ok | asleep | 2 | — |
| wake | ok | waking | 2 | — |
| resume | ok | active | 2 | — |
| stop | power.peer_active | active | 2 | — |
| stop | ok | active | 1 | — |
| stop | ok | off | 0 | — |

仍需核验 O80 供电与唤醒时序、UART 运行模式、动态 DMA 区域归属与地址转换、26C62 驱动 ABI。
