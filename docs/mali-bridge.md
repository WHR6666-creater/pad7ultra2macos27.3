# G925 接口与呈现的离线联调

**同一份玄戒公共源码中存在两条 GPU 内核路径。** 普通版本缺少 25、26，Perf v2.6b 版本实现了两者。O80 尚未确认采用哪个版本，也缺 macOS 27.3 正式版的运行期 ABI 证据。以下结果仅限主机，Metal 加速、屏幕呈现次数和实际刷新率均未知。

## 源码路线

[旧接口审计](mali.md) 的方法表针对 [XringMaliCsf.cpp](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringMaliCsf/XringMaliCsf.cpp#L4255-L4322)。本轮追加核对 [Perf v2.6b](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringPerf/XringMaliCsfPerf120V26b.cpp#L6667-L6701)、NativeMaliMetal 的实际运行层及选源脚本。两条路线均使用相同的 ABI 主版本，仅比较版本号无法区分扩展能力。

- [violin 的移植记录](https://github.com/liang1228/UniXNU-violin/blob/a098e1f93b9424e20e7449a4d91c9d0248af3c5b/porting.toml#L245-L273) 说明作者测试时使用 Perf v2.6b，验收条目写明 iPadOS 27.0.1，macOS 27.3 的组件适配仍在进行。
- [同提交 Stage 9D 的内核构建脚本](https://github.com/liang1228/UniXNU-violin/blob/a098e1f93b9424e20e7449a4d91c9d0248af3c5b/scripts/stage9d/build_stage9d_kernel.py#L194-L198) 在重建分支调用 [KMD 构建脚本](https://github.com/liang1228/UniXNU-violin/blob/a098e1f93b9424e20e7449a4d91c9d0248af3c5b/scripts/stage9d/build_mali_kmd.py#L150-L206)，后者明确选择普通版本的 C++ 文件。没有证据证明这一脚本会自动替换为 Perf，或它就是作者测试报告所用构建方式。
- 本地 [源码报告](../reports/mali-bridge/source.json) 校验 14 份已锁输入。构建脚本仅作为文本读取。两个内核实现和 P6 头文件标注 BSD-2-Clause-Patent，用户态几个受审文件标注 MIT，violin 仓库根许可证为 BSD-2-Clause-Patent。本地状态机独立编写。

## 各方法能确认到哪一步

| 方法 | 公开证据 | 本机处理 |
| --- | --- | --- |
| 22 BO_CPU_SYNC | [单个对象及其范围](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringMaliCsf/XringMaliCsf.cpp#L3746-L3759)，方向 0 或 1 | 检查导入、映射、范围和方向。长度 0 表示剩余范围。局部范围不能证明整块可见 |
| 23 写入开始 | 两个内核都要求非空列表、非零命令号和合法长度。实际 [运行层](https://github.com/liang1228/NativeMaliMetal/blob/a353fdb9656be66bffd669381cb12099e7bcc1c0/runtime/src/nm_mali_runtime.cpp#L4021-L4048) 先判空 | 离屏且无扫描目标时省略整对事件，直接发送空 23、重复或未知资源均拒绝 |
| 24 写入结束 | [用户后端](https://github.com/liang1228/NativeMaliMetal/blob/a353fdb9656be66bffd669381cb12099e7bcc1c0/runtime/include/nm_mali_xring_backend.hpp#L313-L339) 以 4 表示成功，5 表示失败 | 只允许对应命令在两个子队列完成后成功结束。失败可以记录并丢弃，不能进入呈现 |
| 25 已写别名 | [用户传输](https://github.com/liang1228/NativeMaliMetal/blob/a353fdb9656be66bffd669381cb12099e7bcc1c0/runner-ios/include/xring_mali_transport.hpp#L493-L510) 每批最多 32 个，[Perf](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringPerf/XringMaliCsfPerf120V26b.cpp#L1105-L1140) 处理可写的非直接显示对象 | 普通路径拒绝。单独检查 Perf 的批次和角色，直接显示、只读对象不计作已同步 |
| 26 脏别名 | [用户传输](https://github.com/liang1228/NativeMaliMetal/blob/a353fdb9656be66bffd669381cb12099e7bcc1c0/runner-ios/include/xring_mali_transport.hpp#L512-L530) 每批最多 64 个，[Perf](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringPerf/XringMaliCsfPerf120V26b.cpp#L1054-L1103) 追踪同别名的对象，含只读导入 | 普通路径拒绝。Perf 仅对合格的非显示资源判定参数匹配。真实对象归属和缓存效果仍未知 |

25、26 单批输入长度均为 `8 × (1 + 数量)`。分类器仅记录去重后的合成资源类别和批次长度，不创建消息、物理地址或命令流。[P6 角色判定](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringPerf/include/P6MaliSeedSyncCore.h#L46-L76) 排除了直接显示对象的常规脏数据清理。普通内核在 [组提交和等待路径](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringMaliCsf/XringMaliCsf.cpp#L3895-L3948) 还会对导入对象做同步，[具体函数](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringMaliCsf/XringMaliCsf.cpp#L3344-L3355) 限于满足条件的可写对象。这些机制不能证明 22、25、26 等价。本模型不作隐式替换，即使分类通过也不给实际同步记账。

## 提交、完成和呈现

[运行层](https://github.com/liang1228/NativeMaliMetal/blob/a353fdb9656be66bffd669381cb12099e7bcc1c0/runtime/src/nm_mali_runtime.cpp#L4039-L4048) 只在写入开始成功时激活保护。源码中有 3 处显式丢弃 25 的返回值，5 处显式丢弃 26 的返回值，并丢弃了 24 的返回值。这是静态调用点数量。[上游测试模拟对象](https://github.com/liang1228/NativeMaliMetal/blob/a353fdb9656be66bffd669381cb12099e7bcc1c0/runtime/tests/test_nm_mali_runtime.cpp#L122-L156) 为这些操作返回成功，因此相应测试无法证明普通内核支持它们。

[Objective-C 插件](https://github.com/liang1228/NativeMaliMetal/blob/a353fdb9656be66bffd669381cb12099e7bcc1c0/objc/NativeMaliMetalV2/NativeMaliMetalV2.mm#L5160-L5200) 先登记 drawable，在提交时注册完成回调并从回调发起 present。该文件的两个定时入口会忽略传入的时间参数。[运行层完成回调](https://github.com/liang1228/NativeMaliMetal/blob/a353fdb9656be66bffd669381cb12099e7bcc1c0/runtime/src/nm_mali_runtime.cpp#L3585-L3618) 也会在错误状态运行。主机模型在呈现前另查成功状态，对失败或未完成的操作拒绝呈现。

[本地 C 状态机](../drivers/graphics/JinghuMaliBridge.c) 与 [Python 对照实现](../tools/mali_bridge.py) 使用合成的可写导入对象，最多同时 8 个、单个活跃帧。单独的 16 号提交结果事件对应同步返回。只有超时且持有有效完成序号时才允许 17 的等待结果，未完成时禁止释放对象或推断显示。模型将呈现请求、子队列完成、写入结束、present 调用和合成显示确认分别计数。确认事件是测试输入，无法证明显示控制器已经输出画面。

## 复核

在设备工程根目录执行以下命令。

```powershell
python -B -m unittest discover -s tests -p test_mali_bridge.py -v
python -B tools/mali_bridge.py
python -B tools/mali_bridge.py --sources
python -B tools/mali_bridge_native.py --analyze
python -B tools/mali_bridge.py --require-device
```

前两项无需源码缓存。第三项读取本地已锁文本。第四项仅编译项目自有 C 代码，使用现有编译器和 clang-tidy 做双目标静态检查。最后一项在实机未验收时预期退出 2。

- 21 项单测通过。[27 事件合成样例](../fixtures/mali-bridge/dual-queue.json) 包含一次超时恢复。
- [原生回放](../reports/mali-bridge/native-analysis.json) 比较 1,512 条轨迹及 5,184 组别名分类，C 与 Python 一致，包含 128 条独立生成的有效轨迹。拒绝测试逐字段确认状态未被修改。
- arm64 和 arm64e Darwin 两个目标的静态检查均通过。未使用真实 Apple SDK、IOKit 或实机。需要另行核实 O80 的实际链接输入、固件与资源一致性、26C62 组件接口及同一帧的实际扫描输出时序。
