# 26C62 虚拟内存统计判读

**现有源码和合成样例不能证明 O80 已稳定接管接近 10 GiB，也不能预测日常应用还有多少空闲内存。** 首先要确认同一台设备、同一次启动中 XNU 实际管理了哪些物理页，再看持续负载下的空闲变化、压缩、换页和应用是否退出。当前这些实机项均保留未知。

[来源核对和计算结果](../reports/vm-display/sources.json) · [无需源码缓存的合成对照](../reports/vm-display/offline.json)

## 一个会误过目标线的例子

下表只用于展示重复计数。它与 O80 实测容量无关。

|人为指定的量|4 KiB 页数|16 KiB 页数|换算|
|---|---:|---:|---:|
|五个在本例中互斥的分组总量|2,555,904|638,976|9.75 GiB|
|其中 free_count|327,680|81,920|1,280 MiB|
|其中已含的预读页|131,072|32,768|512 MiB|
|扣除预读后的空闲页|196,608|49,152|768 MiB|
|误将预读页另加一次的错误合计|2,686,976|671,744|10.25 GiB|
|10 GiB 的参考页数|2,621,440|655,360|10,737,418,240 B|

本例预先指定空闲、活跃、非活跃、固定驻留、压缩器物理占用五组分别为 1,280、4,096、2,048、2,048、512 MiB。这套人为分组仅用于证明一次重复加法足以让数字跨越 10 GiB。通用判读函数不从这些字段反推受管容量，也不把扣除预读后的数值当作应用随时可分配的内存。10 GB 按十进制为 10,000,000,000 字节，与 10 GiB 相差 737,418,240 字节。

## 读数之间有哪些重叠

|字段或来源|源码证据与适用范围|
|---|---|
|free_count、speculative_count|[host.c](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/kern/host.c#L847-L863)将预读页纳入 free_count，[结构注释](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/mach/vm_statistics.h#L155-L164)也明确两者关系。只在同一份自洽记录中做减法。|
|external_page_count、internal_page_count|[活跃和非活跃入队](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/vm/vm_resident.c#L10795-L10862)也按文件页或匿名页登记。[预读页入队](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/vm/vm_resident.c#L6641-L6645)同时增加预读和外部文件页计数。文件页、队列、空闲分类不能横向相加。示例已把预读放在文件页视角内。|
|purgeable_count|[可丢弃对象的页](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/vm/vm_resident.c#L3622-L3628)另按对象状态统计。不能将这部分、全部非活跃页和全部文件页一起计作额外可释放空间。释放时机、脏页回写和具体重叠量未知。|
|wire_count、throttled_count|[macOS 分支](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/kern/host.c#L863-L879)已将受限页与低地址保留池中的空闲页计入 wire_count，随后还可能有按功能启用的调整。另加 throttled_count 会重复。|
|压缩物理占用、压缩前页数、交换与累计量|[VM_PAGE_COMPRESSOR_COUNT](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/vm/vm_page.h#L208)取压缩对象的驻留页数。[HOST_VM_INFO64](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/kern/host.c#L907-L934)另列压缩前逻辑页数、当前交换页数与累计压缩、换入换出次数。合成例的 512 MiB 物理占用和 1,536 MiB 逻辑页表示不能相加，也不证明多出 1 GiB 实体内存。|
|可用页与受管页|[内存压力通知](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/vm/vm_page.h#L1705-L1729)的计算随编译配置和动态分页条件变化。[VM_KERN_COUNT_MANAGED](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/vm/vm_resident.c#L11825-L11832)取 vm_page_pages 换算，两者回答的问题不同。|
|带标签页的统计|[扩展字段](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/mach/vm_statistics.h#L176-L210)有页数、累计事件以及直接按字节表示的 compressed_tag_storage_bytes。该字节字段不能再乘页长。|

## 计数长度和刷新条件

[host_info.h](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/mach/host_info.h#L244-L258)用字段偏移或整个结构大小除以 integer_t 大小，得到返回计数。按[结构成员顺序](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/mach/vm_statistics.h#L142-L210)和 [ARM 类型声明](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/mach/arm/vm_types.h#L86-L98)，以 integer_t、natural_t 各 4 字节及结构 8 字节对齐为条件，得到以下布局。这是源码推导，未测量目标系统的实际 ABI。

|HOST_VM_INFO64 修订|返回字数|字节数|覆盖字段数|本级新增内容|
|---|---:|---:|---:|---|
|REV0|24|96|15|空闲、活跃、非活跃、固定驻留、预读、可丢弃和基础累计量|
|REV1|38|152|24|压缩、换入换出、受限页、文件页、匿名页及逻辑页|
|REV2|40|160|25|当前已交换页|
|REV3|62|248|36|标签相关字段|

读取范围以[返回计数](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/kern/host.c#L900-L967)为准。请求字数、结构字节数与物理页数使用不同单位。缺失的字段保留未知，不补零。即使覆盖了全部字段，也没有获取到物理页所有权证明。

[用户侧入口](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/kern/host.c#L1061-L1084)可能直接返回缓存。对受该逻辑约束的请求，源码按[统计类别和修订版](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/kern/host.c#L630-L705)选择缓存项，[窗口定义](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/kern/host.c#L586-L590)为 1 秒，具体请求限额在 2 至 10 之间变化。[缓存路径](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/kern/host.c#L783-L815)不提供能让这组 VM 字段单独证明新鲜程度的时间戳。轮询间隔和前后数值是否相同都不足以反推是否命中缓存。同一次新读取也不能保证所有队列计数原子一致。

工具仅在自造样本中显式标记“已知新读取”“已知缓存”“来源未知”。两份样本仅在同一模拟启动、同一页长和字段覆盖、时间递增、累计计数未倒退且均为已知新读取时才给出差值。合成新读取对的空闲量减少 256 MiB，累计压缩事件增加 300。缓存和来源未知两组均不给出差值。模拟时间戳和状态不属于原始 HOST_VM_INFO64 返回结构。

## 六处候选变动

选用 26C62 候选 `bc328341` 的 172 项有序清单和 XNU `ac9718fb` 的 6 份统计相关文本。只读核对声明和条件，未应用补丁或改变 VM 参数。

|序号|候选变动与判读|
|---|---|
|75|[空闲降级预警](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/patches/xnu-12377/arm64-memorystatus-idle-warn.patch#L83-L106)观察进程占用和非活跃限制。预警不保证该进程归还了页。|
|123|[内存压力策略](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/xnuconfig-macos-memorystatus-policy.patch#L47-L80)有面向 macOS 的条件分支。其他设备的进程退出观察不能证明 O80 的稳定性。|
|143|[启动载荷记账](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/memwired-booter-size-accounting.patch#L15-L29)在特定分支防止较小的实际尺寸造成差值回绕。[诊断统计](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/vm/vm_resident.c#L11799-L11832)把启动器尺寸计入 wired 总量，并单列启动器占用。它与 HOST_VM_INFO64 的 wire_count 口径不同。未核对该补丁的完整目标函数或实际启用状态。|
|159|[请求计数日志](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/host-vm-stats-count-ratelimit.patch#L10-L34)的原始 13 行上下文与 host.c 对应。新增条件限制同类日志的输出次数，不改变统计数据或读取缓存规则。|
|160|[页回收平衡](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/xnuconfig-macos-pageout-balance.patch#L17-L43)涉及文件缓存和匿名页回收选择。仅凭这些条件无法推导稳定运行时可获得多少空间。|
|162|[活跃状态转换预警](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/switch-memorystatus-clean-warn.patch#L51-L72)在特定进程状态转换时触发警告逻辑。警告次数不能换算为回收字节数。|

## 已有样本与复跑

工程原有的[合成交接报告](../reports/handoff-record/demo.json)中，4 份完整样本的受管量均为 1,088 MiB，空闲量均为 128 MiB。这些数值由[样例生成器](../tools/handoff_record_demo.py)预先指定。4 KiB 页对应 278,528 个受管页和 32,768 个空闲页，16 KiB 页对应 69,632 和 8,192 页。另 4 份只有交接信息，工具保留空值。原记录没有给出能证明其空闲字段等同于 HOST_VM_INFO64 的修订、来源新鲜度及预读口径，不能与后者直接混算。

```powershell
python -B -m unittest discover -s tests -p test_vm_display.py
python -B tools/vm_display.py
python -B tools/vm_display.py --sources
python -B tools/vm_display.py --sources --require-target
```

前两条不需要 refs。第三条读取已固定文本与现有合成报告，若合成报告缺失会记录 not_present。最后一条预期返回 2，保留设备验收限制。所有入口均不接受实机记录、不调用系统统计接口，也不修改显示值、内存配置或上游文件。
