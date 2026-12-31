# 来源与许可 / Third-party notices

本项目是独立的社区研究工程，与小米、Apple、UniXNU 以及下列参考项目没有官方隶属关系。[MIT](LICENSE) 适用于本工程有权许可的原创代码、文档与样本。商标、外部依赖及第三方内容保留各自的权利与许可。

本仓库不随附参考仓库的工作树、上游补丁包、Apple 软件、原厂固件、编译器或编译产物。锁文件中的路径、版本、标识、接口名与哈希用于追溯本地研究。引用、读取或在本地对照编译外部材料不改变原许可。外部项目的具体文件声明优先于下表的概览。

| 来源 | 研究内容与许可依据 |
|---|---|
| [UniXNU](https://github.com/UniXNU/UniXNU)、[DarwinBoot](https://github.com/UniXNU/DarwinBoot)、[一加平板](https://github.com/yzddmr6/onepluspad-2pro-macos) | 分层配置、内存窗口、设备树解析。对照提交的仓库许可为 BSD-2-Clause-Patent |
| [Mu-XringO1](https://github.com/ayyy7128/Mu-XringO1)、[Mu-Silicium](https://github.com/Project-Silicium/Mu-Silicium)、[Mu Basecore](https://github.com/microsoft/mu_basecore) | O80 引导交接与 UEFI 类型。以所选文件中的许可证声明为准 |
| [violin](https://github.com/liang1228/UniXNU-violin)、[Xring O1 common](https://github.com/liang1228/UniXNU-xring-o1-common)、[NativeMaliMetal](https://github.com/liang1228/NativeMaliMetal) | 同芯片板级差异、图形接口对照。对照提交的仓库许可为 BSD-2-Clause-Patent |
| [jinghu-linux](https://github.com/ayyy7128/jinghu-linux)、[O1-WoA-Drivers](https://github.com/ayyy7128/O1-WoA-Drivers) | 设备识别、触控、显示及电源线索。对照提交的仓库许可为 MIT |
| [UniXNU-jinghu](https://github.com/ayyy7128/UniXNU-jinghu/tree/f9be44617367833b23cf505d06498d66ef479158) | Boot 140 的 O80 标识、显示确认、功放顺序和休眠对照。仓库[许可](https://github.com/ayyy7128/UniXNU-jinghu/blob/f9be44617367833b23cf505d06498d66ef479158/LICENSE)为 BSD-2-Clause-Patent，各文件声明优先。未随本工程分发上游驱动 |
| [QEMU](https://www.qemu.org/)、[EDK II](https://github.com/tianocore/edk2) | Ubuntu 提供的模拟器和虚拟固件只用于本地验证。分发内容不含模拟器、固件、引导介质或临时编译产物 |
| [MiCode](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/tree/dijun-v-oss) | 从公开设备树及头文件中提取板级事实。逐文件查看 SPDX，未分发原厂设备树或内核 |
| [Apple XNU](https://github.com/apple-oss-distributions/xnu)、[26C62 候选](https://github.com/myendless1/UniXNU) | 公共源码和结构布局对照。XNU 文件含 APSL 等许可声明，具体内容以对应提交为准 |
| [XnuPrelink](https://github.com/UniXNU/XnuPrelink/tree/a16e1e59edf494ceb82bf96279b5aa942d7d89e2) | 本地使用只读解析部分核对参考缓存、依赖与接口。对照仓库许可为 BSD-2-Clause-Patent |
| [QEMU](https://www.qemu.org/) | 本地 Ubuntu 的 8.2.2 用户态模拟器，仅运行独立测试程序。未分发工具或系统镜像 |
| [libfdt](https://github.com/dgibson/dtc)、[Linux DTC](https://github.com/torvalds/linux/tree/v4.14/scripts/dtc) | 本地交叉校验，未随仓库分发源码或可执行文件 |

[正式版核验](docs/bringup.md)中的 Apple 恢复包成员仅在本地读取。公开结果限于版本、摘要、大小、分类和统计等核对信息，不包含系统组件。

[O1 处理器设备树](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/0b426219a9a24b56c1593ebc84edb8a3f3b897b0/xring-dts/O1/soc/O1_cpu.dtsi)的文件标识为 (GPL-2.0+ OR MIT)，Copyright 2022 XiaoMi。板级空闲时间和频点表采用该文件的事实数据，按 MIT 分支保留上述声明及[MIT 许可全文](LICENSE)。本库独立实现了决策和测试，不分发原始设备树。

详细依据见[环境记录](reports/environment.md)、[第一批版本锁](repo-lock.json)、[补充锁](reports/p1-lock.json)和[板级来源表](reports/board-delta.md)。[仓库索引](fixtures/repositories.json)仅供发现和复核。列入索引不表示项目已参与、授权或通过本板测试。

## Linux 内核链接所用的本地外部材料

[源码版本索引](tools/xnu_host/sources.lock)记录独立工作树。核对提交与本地使用不会授予再分发权限。外部代码及其原有声明保存在本地，当前仓库不分发上游源文件、补丁正文、编译器、内核或库文件。

- [Apple 开源发行库](https://github.com/apple-oss-distributions)提供 XNU、DriverKit、TrustCache 公开头、Libc、libpthread、libdispatch、libplatform、AvailabilityVersions 与 bootstrap_cmds。请逐文件遵守 APSL 及其他适用条款。
- [LLVM](https://github.com/llvm/llvm-project)、[cctools-port](https://github.com/tpoechtrager/cctools-port)、[Swift libdispatch](https://github.com/swiftlang/swift-corelibs-libdispatch)、[iig-port](https://github.com/Nyktis/iig-port)、[lzfse](https://github.com/lzfse/lzfse)用于构建与本地检查。各自源文件和构建工具依赖适用其原许可。
- [ArmDTPlatform](https://github.com/UniXNU/ArmDTPlatform)、[XRING O1](https://github.com/liang1228/UniXNU-xring-o1-common)和 [26C62 适配分支](https://github.com/myendless1/UniXNU)用于独立设备配置及平台库构建，根目录标明 BSD-2-Clause-Patent。Apple 及其他第三方材料适用各自声明。
- [同机型 Linux 构建参考](https://github.com/wenjinliuu/Xiaomi-Pad-7-Ultra-OS/tree/8ba3bf8f31b0f699b73127fec9ac8d41fba67596)固定版本未见根许可证。仅对照其公开记录，在本机工作副本引用三项兼容补丁。未将其脚本或补丁作为 MIT 内容发布。复建者应自行确认适用权限。

## Jinghu Meter 原生菜单栏

[同机型上游](https://github.com/ayyy7128/UniXNU-jinghu/tree/1bf28c2339140b5e8216fa2494ab1f90da44bc64) 的 JinghuStatus、电池和显示驱动用于核对公开字段、单位与更新方式。[来源清单](tools/menubar/sources.lock.json)单独记录固定提交及文件摘要。仓库许可为 BSD-2-Clause-Patent，各源文件声明优先。应用由本项目独立实现，没有打包上游源码、驱动或苹果系统库。

应用构建依赖 [purego v0.11.3](https://github.com/ebitengine/purego/tree/v0.11.3)，作者为 The Ebitengine Authors，采用 [Apache-2.0](https://github.com/ebitengine/purego/blob/v0.11.3/LICENSE)。[Go 运行库](https://go.dev/LICENSE)的许可独立适用。公开树只保留版本与摘要。构建脚本会在本地应用的 Resources 中包含项目 MIT 许可、Go 许可、purego 许可及说明。

## 自编应用样本

[湖畔阅读笔记](docs/app-session.md)是虚构的中文样本。图表和正文由本项目编写，DOCX 内没有宏或外部关系。PDF 内嵌 Noto Sans SC 字体子集。字体信息为 © 2014–2021 Adobe (http://www.adobe.com/), with Reserved Font Name ‘Source’. 字体采用 [SIL Open Font License 1.1](https://openfontlicense.org/open-font-license-official-text/)，其许可独立于文档正文。仓库不分发独立字体文件。

The MIT license covers original project material. The projects cited above retain their respective licenses. The fictional sample PDF embeds a subset of Noto Sans SC under the SIL Open Font License 1.1. The DOCX generator uses python-docx. Its MIT notice is reproduced below for the default document template.

    The MIT License (MIT)
    Copyright (c) 2013 Steve Canny, https://github.com/scanny
    
    Permission is hereby granted, free of charge, to any person obtaining a copy
    of this software and associated documentation files (the "Software"), to deal
    in the Software without restriction, including without limitation the rights
    to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
    copies of the Software, and to permit persons to whom the Software is
    furnished to do so, subject to the following conditions:
    
    The above copyright notice and this permission notice shall be included in
    all copies or substantial portions of the Software.
    
    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
    IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
    FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
    LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
    OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
    THE SOFTWARE.
