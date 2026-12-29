# 26C62 内存补丁顺序与静态前提

**六项重点补丁有五项通过本工具的严格检查。** 第 146 项的 24 段都能找到原文，但一处片段头的行数增量不自洽。该项整体回滚，报告保留失败原因。当前没有可据此授权的 Bank0 或 Bank2 区间，也没有测得 12 GB 机型的实际可用容量。

[逐段结果](../reports/kernel-memory/sources.json)给出每段的补丁行号、原文命中数、偏移和严格结论。[无源码样例](../reports/kernel-memory/offline.json)仅验证工具自身。

[独立 Linux 内核构建](xnu-host.md)采用 Git 实际应用选出的 65 项补丁，含第 122 项与第 146 项。两项都已编入内核。以下是严格文本检查的历史口径，源码可应用与设备内存授权仍分开记录。

## 核对范围

沿用 [Format 2 三层样例](kernel-series.md) 的候选 [26C62 配置](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/profile.toml)，基于 [XNU 12377.121.6](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/APPLE_LICENSE)。依次解析 90 个架构条目、1 个设备选择的 SoC 条目及 81 个系统条目。顺序摘要、Git 文件标识、SHA-256 和提交均须匹配本地锁。

本次核对 172 个条目中的 22 项，涉及 15 份目标源码。额外读取三份类型头和一份早期内存声明，共 19 份固定 XNU 输入。六项重点补丁覆盖全部 56 段，另 16 项只核对落在同一批文件上的 39 段。到第 146 项为止仍有 124 个条目未纳入片段核对，后续 26 项也未核对。不同时间缓存的文件数量会变化。

|顺序|重点补丁|段数|可核实的影响|
|---|---|---:|---|
|13|[zzx-pmap-sync-64bit-pa](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/patches/xnu-12377/zzx-pmap-sync-64bit-pa.patch)|2|两个同名 pmap 文件的物理页号转换改为先扩宽再左移。两条路径按完整文件名分别校验。|
|14|[native-quiet-managed-page-report](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/patches/xnu-12377/native-quiet-managed-page-report.patch)|2|改变开发版的映射日志条件。未增加受管页，不能据此判断映射正常。|
|91|[05-xring-o1-pmap-wc-and-sh-inner](https://github.com/liang1228/UniXNU-xring-o1-common/blob/42939304126d8d211d0a5f234c2f0ec7cd6487be/patches/xnu/05-xring-o1-pmap-wc-and-sh-inner.patch)|5|三段位于普通 pmap，另两段位于共享的 proc_reg.h。涉及写合并、I/O 属性转换、缓存同步及共享属性。|
|122|[window-memory-excluded-ranges](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/window-memory-excluded-ranges.patch)|19|消费 darwinboot-memory-excluded，给孔洞保留页数组位置，单独统计排除页。|
|132|[payload-boot-memory-report](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/payload-boot-memory-report.patch)|4|引入启动载荷报告与计数，不能据此认定任何内存已经归还。|
|146|[window-outside-memory-adoption](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/window-outside-memory-adoption.patch)|24|引用第 122 项定义的区间类型，读取 darwinboot-memory-outside 和 darwinboot-memory-outside-kept。严格检查失败。|

## 两个疑似冲突与一个保留问题

比较器只在内存中匹配逐行 SHA-256 指纹。空格、制表符和上下文必须完整一致。某段只有一个精确命中时允许其行号整体平移，报告单独记录位移。出现多个命中时，声明的旧行号加同文件已经累积的行数变化必须等于新行号，且该位置必须精确命中。工具不使用最近位置、不裁剪上下文。重复片段仍明确标记。

1. [第 146 项第 18 段](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/window-outside-memory-adoption.patch#L439)在 arm_vm_init.c 有两个相同的前文。仅看六项时投影命中第 1907 和 1934 行，两个都不符合锚点。[第 67 项](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/patches/xnu-12377/native-4k-block-split.patch#L4)净增 13 行，[第 142 项](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/memwired-kc-segment-release.patch#L27)再增 48 行，合计 61 行。补齐前文后命中第 1968 和 1995 行。该文件本补丁前两段共增 130 行，旧行 1865 加 130 得 1995，和新行标注相符。这个结论只对所检查的子集成立，未决定实机页大小。
2. [第 146 项第 20 段](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/window-outside-memory-adoption.patch#L488)在 machine_routines.c 的前文依赖 [第 133 项](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/payload-addon-release.patch#L128)。单独带入第 132 项会改变该处前文。按真实顺序加上 133 和 142 后能够唯一命中，无须改动源码。
3. [第 146 项第 22 段](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/window-outside-memory-adoption.patch#L620)原文唯一命中，但 sleh.c 内相邻两段所标的新旧行号与前段净增量相差 1 行。只核对行数和文本指纹，未检查或修改异常、保护或探测逻辑。[独立 Git 核对](kernel-gitcheck.md)确认本工具会因该差异拒绝此项，行号偏移本身不足以确定 Git 必然失败。

六项中 55 段唯一命中、1 段由双行号定位。22 段存在整体行号平移。头部增量不一致的 1 段也计入唯一命中。全部 95 段中 94 段唯一命中、1 段由双行号定位。发生冲突时整个条目不更新指纹，失败文件的后续片段会标记为受阻，其他文件仍作独立诊断。后续条目只能使用上一份通过检查的状态。

### 去掉前置项的对照

|有意去掉的项|观察到的差异|
|---|---|
|除六项之外的全部前置文本|146 的第 18 段歧义，第 20 段缺少前文。|
|67 或 142|146 的第 18 段都无法同时满足两个行号。|
|122|146 的第 16 段缺少前文，也失去区间类型声明。|
|132|133 的第 3 段先出现前文缺失，后续诊断受到回滚影响。|
|133|142 的第 2 段和 146 的第 20 段缺少前文。142 回滚后还会影响 146 的第 18 段。|
|139|没有新增文本冲突，但丢失了线性页数组下提前建立 radix 根的逻辑。单靠片段匹配无法判断运行时依赖。|

## 影响容量判断的边界

- [ppnum_t 与 vm_address_t](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/mach/vm_types.h#L49-L78)、[LP64 的 vm_offset_t](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/mach/arm/vm_types.h#L103-L113)及 [ptoa](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/mach/vm_param.h#L111-L117)说明了先扩宽的必要性。合成例中页长为 4 KiB 时第 1,048,576 页、16 KiB 时第 262,144 页都对应 4 GiB 边界。先按 32 位左移会回绕到零，先转为 LP64 地址再左移能保留高位。此例不代表该物理区间属于设备。
- 第 91 项改动的共享宏在普通 [pmap.c](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm/pmap/pmap.c#L6045-L6059)、[pmap_data.c](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm/pmap/pmap_data.c#L3999) 和 [arm_vm_init.c](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm64/arm_vm_init.c#L888) 中分别有 6、2、3 行引用。结果只说明影响范围，不能证明 O80 的 DMA 一致性、显示扫描或 GPU 路径有效。
- [arm_init.c 第 560–570 行](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/arm/arm_init.c#L560-L570) 从 /chosen 读取 dram-base、dram-size，最低物理页号取自 gDramBase。[vm_resident.c](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/vm/vm_resident.c#L2900-L2905) 在线性页数组配置下用 radix 树记录区间 [pmap_first_pnum, vm_pages_first_pnum) 内的早期页。[第 139 项](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/payload-radix-root-at-startup.patch#L24-L41)只在前者严格小于后者且根为空时提前建立根。本轮没有运行时的边界证据。
- 第 122 项将初始报告页数减去排除页。后续 [vm_page_create_canonical 调用链](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/osfmk/vm/vm_resident.c#L3194-L3226)已由 vm_page_create 增加受管页计数。不能把同一批新增页再叠加给已更新的 vm.pages，也不能把受管页、空闲页和载荷报告相加。当前工具不预测可用 GiB。

## 复跑

在工程根目录运行以下命令，均不连接设备或网络。

```powershell
python -B -m unittest discover -s tests -p test_kernel_memory.py -v
python -B tools/kernel_memory.py
python -B tools/kernel_memory.py --sources
python -B tools/kernel_memory.py --sources --require-clean
python -B tools/kernel_memory.py --require-target
```

前两项不需要 refs。第三项成功生成来源报告时返回 0，实际结论见 strict_subset_consistent 和 rejected_slots。本次最后两项预期返回 2，分别说明第 146 项的行数冲突仍存在、实机目标仍受阻。源码丢失、锁漂移或格式异常同样返回 2，并用 invalid 覆盖之前的对应报告。工具不运行上游构建脚本，不写补丁、改后源码、内核或设备包。
