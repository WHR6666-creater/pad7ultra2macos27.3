# DTC 主机编译与独立 FDT 对照

已在 Windows x64 工程目录构建完整的 DTC 1.4.4-g756ffc4f。原有 [FDT 测试](../tests/test_fdt.py) 38 项通过，零跳过。另有 29 次独立合成调用，其中 7 次按预期拒绝。未读取真实设备树、未修改设备，也未写入任何部署包。

## 固定输入

- GitHub 上 [Linux v4.14 的提交](https://github.com/torvalds/linux/commit/bebc6082da0a9f5d47a1ea2edc099bf671058bd4) 为 `bebc6082da0a9f5d47a1ea2edc099bf671058bd4`。从该提交只读取 23 份文本，包含 [Makefile](https://github.com/torvalds/linux/blob/bebc6082da0a9f5d47a1ea2edc099bf671058bd4/scripts/dtc/Makefile)、[版本声明](https://github.com/torvalds/linux/blob/bebc6082da0a9f5d47a1ea2edc099bf671058bd4/scripts/dtc/version_gen.h)、[COPYING](https://github.com/torvalds/linux/blob/bebc6082da0a9f5d47a1ea2edc099bf671058bd4/COPYING)、C 源码、头文件及生成前后的语法文件。
- [来源清单](../reports/dtc-project/sources.json)单独记录各文件的 Git 对象标识与 SHA-256。原始文件在 `refs/torvalds/linux/bebc6082da0a9f5d47a1ea2edc099bf671058bd4/`。保留原始版权、许可、Bison 例外及逐文件说明。原文未作替换，未调用上游构建脚本，也没有下载预编译 DTC。
- [原始词法](https://github.com/torvalds/linux/blob/bebc6082da0a9f5d47a1ea2edc099bf671058bd4/scripts/dtc/dtc-lexer.l)及[原始语法](https://github.com/torvalds/linux/blob/bebc6082da0a9f5d47a1ea2edc099bf671058bd4/scripts/dtc/dtc-parser.y)与随同发布的 [Flex 文件](https://github.com/torvalds/linux/blob/bebc6082da0a9f5d47a1ea2edc099bf671058bd4/scripts/dtc/dtc-lexer.lex.c_shipped)、[Bison C 文件](https://github.com/torvalds/linux/blob/bebc6082da0a9f5d47a1ea2edc099bf671058bd4/scripts/dtc/dtc-parser.tab.c_shipped)和[Bison 头文件](https://github.com/torvalds/linux/blob/bebc6082da0a9f5d47a1ea2edc099bf671058bd4/scripts/dtc/dtc-parser.tab.h_shipped)均来自同一提交。仅在隔离构建目录为后三个文件去掉文件名后缀 `_shipped`，内容逐字节一致。
- [主程序](https://github.com/torvalds/linux/blob/bebc6082da0a9f5d47a1ea2edc099bf671058bd4/scripts/dtc/dtc.c)、[DTB 编解码](https://github.com/torvalds/linux/blob/bebc6082da0a9f5d47a1ea2edc099bf671058bd4/scripts/dtc/flattree.c)、[目录读取前端](https://github.com/torvalds/linux/blob/bebc6082da0a9f5d47a1ea2edc099bf671058bd4/scripts/dtc/fstree.c)、[文本输出](https://github.com/torvalds/linux/blob/bebc6082da0a9f5d47a1ea2edc099bf671058bd4/scripts/dtc/treesource.c)和[语义检查](https://github.com/torvalds/linux/blob/bebc6082da0a9f5d47a1ea2edc099bf671058bd4/scripts/dtc/checks.c)等 11 个上游对象全部按 Makefile 核对并链接。另加入一个本地 [Windows 兼容对象](../tests/native/dtc_windows.c)，负责二进制标准流、长短选项、CRT 文件接口和目录枚举。兼容层没有设备树解析、序列化或结果替换逻辑。

## 编译与验证

已复验项目内 Zig 0.17.1 归档的签名及摘要，逐字节核对 C 前端与内建头文件。使用已安装的 MSVC 14.41.34120 和 Windows SDK 10.0.22621.0 链接。此工具绑定本机的这组工具路径与当前可执行文件摘要。全部 C 对象启用 `-Werror`，Windows 适配代码另启用 `-Wall -Wextra`。

[原始 util.h](https://github.com/torvalds/linux/blob/bebc6082da0a9f5d47a1ea2edc099bf671058bd4/scripts/dtc/util.h#L28-L47) 中 die 始终调用 exit(1)，原头只对 GNU 目标声明该函数不返回。Windows [声明头](../tests/native/dtc_windows.h)为同一内部函数补充不返回的前置声明，编译前核对原型和函数尾部。[data.c](https://github.com/torvalds/linux/blob/bebc6082da0a9f5d47a1ea2edc099bf671058bd4/scripts/dtc/data.c#L171-L198) 的返回路径警告由此解决，未关闭相关诊断。原版词法器与解析器存在同名暂定定义，沿用旧式 C 的 `-fcommon` 语义。全量编译和链接零警告。

|项目|核验结果|
|---|---|
|程序|[build/dtc-project/dtc.exe](../build/dtc-project/dtc.exe)，268800 字节，仅在本机工程使用|
|SHA-256|`a2a37cb9cd2f2cad7541c6d117a37210c7687844d61a9a35b95fa39debb3382a`|
|构建核对|[对象清单与编译记录](../reports/dtc-project/build.json)，连续两次编译得到相同程序摘要|
|测试记录|[独立测试和原测试结果](../reports/dtc-project/synthetic.json)，原测试文件前后摘要一致|

## 有效范围与样本校验

- 合成数据覆盖 DTS、DTB、目录输入，DTS、DTB、汇编文本与空输出，版本 1、2、3、16、17，64 位保留区，8 至 64 位整数，表达式，引用、符号与别名，包含文件、二进制数据和依赖记录。汇编文本只检查输出标记。
- [主样本生成器](../fixtures/fdt/make_fixture.py)已改用带单元地址的 framebuffer 节点名。检查器从 reg 的首个 64 位地址单独计算预期名称，再核对所有属性和保留区。主样本和其他成功用例的诊断输出均为空。原测试代码和断言未改。对两个独立的小样本，工具将 `unit_address_vs_reg` 升为错误，带单元地址者通过，缺少单元地址者按预期被拒绝。其余六次拒绝分别覆盖语法、重复属性、非法位宽、未知选项、歧义选项、缺少参数。
- 本版本仅用于历史源码与自造数据的离线交叉验证。Windows 兼容层使用窄字符 CRT 路径，未验证任意 Unicode 路径或任意外部输入。检查入口只允许内置样本。未验证 O80 的真实 FDT、内存所有权或启动结果。

## 本地复跑

从工程根目录依次运行以下命令。三者默认均不联网，使用已经核定的本地缓存。

```powershell
python -B tools/dtc_project_sources.py
python -B tools/dtc_project.py
python -B tools/dtc_project_check.py
```

源缓存缺失时，只有给第一条命令额外添加 `--fetch` 才请求列出的 GitHub 固定文本。现有文件如有差异即停止，不自动覆盖。每次检查均先核实可执行文件、编译记录、兼容层和上游文本。合成输入在构建目录内临时创建，输出完成后清理。原测试使用原文件与原断言，只向新测试进程传入含构建目录的独立环境，调用进程和系统 PATH 均保持原值。
