# 来源与许可 / Third-party notices

本项目是独立的社区研究工程，与小米、Apple、UniXNU 以及下列参考项目没有官方隶属关系。[MIT](LICENSE) 适用于本工程有权许可的原创代码、文档与样本。商标、外部依赖及第三方内容保留各自的权利与许可。

本仓库不随附参考仓库的工作树、上游补丁包、Apple 软件、原厂固件、编译器或编译产物。锁文件中的路径、版本、标识、接口名与哈希用于追溯本地研究。引用、读取或在本地对照编译外部材料不改变原许可。外部项目的具体文件声明优先于下表的概览。

| 来源 | 研究内容与许可依据 |
|---|---|
| [UniXNU](https://github.com/UniXNU/UniXNU)、[DarwinBoot](https://github.com/UniXNU/DarwinBoot)、[一加平板](https://github.com/yzddmr6/onepluspad-2pro-macos) | 分层配置、内存窗口、设备树解析。对照提交的仓库许可为 BSD-2-Clause-Patent |
| [Mu-XringO1](https://github.com/ayyy7128/Mu-XringO1)、[Mu-Silicium](https://github.com/Project-Silicium/Mu-Silicium)、[Mu Basecore](https://github.com/microsoft/mu_basecore) | O80 引导交接与 UEFI 类型。以所选文件中的许可证声明为准 |
| [violin](https://github.com/liang1228/UniXNU-violin)、[Xring O1 common](https://github.com/liang1228/UniXNU-xring-o1-common)、[NativeMaliMetal](https://github.com/liang1228/NativeMaliMetal) | 同芯片板级差异、图形接口对照。对照提交的仓库许可为 BSD-2-Clause-Patent |
| [jinghu-linux](https://github.com/ayyy7128/jinghu-linux)、[O1-WoA-Drivers](https://github.com/ayyy7128/O1-WoA-Drivers) | 设备识别、触控、显示及电源线索。对照提交的仓库许可为 MIT |
| [MiCode](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/tree/dijun-v-oss) | 从公开设备树及头文件中提取板级事实。逐文件查看 SPDX，未分发原厂设备树或内核 |
| [Apple XNU](https://github.com/apple-oss-distributions/xnu)、[26C62 候选](https://github.com/myendless1/UniXNU) | 公共源码和结构布局对照。XNU 文件含 APSL 等许可声明，具体内容以对应提交为准 |
| [libfdt](https://github.com/dgibson/dtc)、[Linux DTC](https://github.com/torvalds/linux/tree/v4.14/scripts/dtc) | 本地交叉校验，未随仓库分发源码或可执行文件 |

详细依据见[环境记录](reports/environment.md)、[第一批版本锁](repo-lock.json)、[补充锁](reports/p1-lock.json)和[板级来源表](reports/board-delta.md)。[仓库索引](fixtures/repositories.json)仅供发现和复核。列入索引不表示项目已参与、授权或通过本板测试。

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
