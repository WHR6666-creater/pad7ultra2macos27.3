# G925 用户层与内核层接口核查

**本页仅讨论普通 XringMaliCsf。** 该路径缺少两项同步扩展。同提交的 Perf v2.6b 另有实现，详见[版本与选择器比较](mali-bridge.md)。 对照仅覆盖公开源码中的声明、参数布局及一条合成的消息顺序。ABI 主版本一致仍不足以认定两层完全兼容。尚不能推断 O80 的 Metal、WindowServer 硬件合成和唤醒可用。

## 证据

[violin 的 feeds.toml](https://github.com/liang1228/UniXNU-violin/blob/a098e1f93b9424e20e7449a4d91c9d0248af3c5b/feeds.toml) 同时固定 Xring O1 common 和 NativeMaliMetal。复核脚本校验这份清单与四份源码的 SHA-256，结果见 [abi.json](../reports/mali/abi.json)。

| 路径与符号 | 所锁内容 | 结论 |
| --- | --- | --- |
| [XringMaliCsfABI.h](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringMaliCsf/XringMaliCsfABI.h#L21-L80) 的 XRING_MALI_ABI_VERSION、METHOD_MAX | v2，最大选择器 24。消息使用小端自然对齐的定宽字段 | 只采用消息结构作本机编译期核对 |
| [XringMaliCsf.cpp](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringMaliCsf/XringMaliCsf.cpp#L4255-L4322) 的 externalMethod | 固定表处理 1–22，单独处理 23/24 | 将固定表与 handleMethod 的输入、输出类型和独立字节数逐项对照 |
| [xring_mali_transport.hpp](https://github.com/liang1228/NativeMaliMetal/blob/a353fdb9656be66bffd669381cb12099e7bcc1c0/runner-ios/include/xring_mali_transport.hpp#L466-L529) 的 scanout_write_begin、sync_written_aliases、sync_dirty_aliases | 用户侧可构造空别名列表，内核的 23 号方法拒绝仅有 16 字节头的请求。用户侧另引用 25、26 | 空列表、缺失扩展按阻断处理。实际使用频率和上层回退策略尚未核实 |
| [nm_mali_xring_backend.hpp](https://github.com/liang1228/NativeMaliMetal/blob/a353fdb9656be66bffd669381cb12099e7bcc1c0/runtime/include/nm_mali_xring_backend.hpp#L313-L339) 的 XringMaliLiveBackend | 两个扩展都可到达传输层。构造函数带有 violin 初始化，open_device 请求双子队列及 tiler heap | O80 需独立确认硬件属性、内存一致性、实际授权接口和运行期 ABI |
| [传输层的分配对齐](https://github.com/liang1228/NativeMaliMetal/blob/a353fdb9656be66bffd669381cb12099e7bcc1c0/runner-ios/include/xring_mali_transport.hpp#L326-L334) | WC 路径按 16 KiB 对齐，align_log2 为 14 | 此项无法决定正式版 XNU 基页大小，4 KiB 与 16 KiB 的主机内存评估均需保留 |

19 个内核已声明方法在用户端有符号引用，另有上述 2 个扩展。此处统计的是去除注释后的符号，不代表调用次数、动态分支覆盖率或用户态插件构建成功。脚本不复用或执行上游的权限探测路径。

## 离线重放

```powershell
python -m unittest discover -s tests -p "test_mali*.py" -v
python tools/mali_abi.py
```

第一条只需 Python 标准库。第二条检查本地已锁文件，依赖 Python 3.11 以上和 C11 编译器。Windows 下调用 MSVC 的 /W4 /WX /Zs 对 [mali_layout.c](../tests/native/mali_layout.c) 做语法及静态断言检查。该翻译单元直接包含原始的 XringMaliCsfABI.h，触发其 33 条结构大小断言，另核对本地的关键字段偏移、选择器和两种扫描输出消息头。未生成目标文件，未链接驱动或加载 IOKit。common 的头文件标注 BSD-2-Clause-Patent，NativeMaliMetal 根许可证为 BSD-2-Clause-Patent，两个被审阅的 C++ 头各自标注 MIT。其余三份源码只作为文本输入。

[合成夹具](../fixtures/mali/dry-run.json) 使用 9 条元数据检查查询、创建队列组与堆、开始扫描输出写入、双队列提交、完成、回收的状态顺序。只存长度、序号和标记，没有 GPU 地址、可执行指令、实机事务或设备权限行为。7 项 unittest 全部通过，失败与跳过为 0。负例包括错误 ABI 与回包长度、空列表、未知选择器、队列顺序、失败的完成状态和错误构建号。

**验收边界**　主机检查为 host-verified。O80 和 26C62 运行期验证为 planned，blocked 原因为缺少两项扩展的匹配实现、正式版 Metal/IOKit 组件证据以及目标板实测。不得将该结果登记为 Metal 或 120 Hz 实机通过。
