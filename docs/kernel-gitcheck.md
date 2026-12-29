# 26C62 内存片段的行号与 Git 核对

**第 146 项仍未通过本地严格审计。单凭一行坐标差异，不能断定上游 Git 会拒绝它。** 本页这组小型对照没有应用第 146 项。后续[独立构建](xnu-host.md)实际通过了该项的 Git 检查并完成链接。使用的是 65 项清单，未验证整个 172 项序列。

[独立记录](../reports/kernel-gitcheck/git-check.json)保留了版本、证据行号、算术复核和真实 Git 的 9 次对照结果。[原始严格结果](../reports/kernel-memory/sources.json)保持原样。

## 候选构建实际采用什么工具

在锁定的 26C62 候选提交中，[release 的检查模式](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/scripts/unixnu/cli.py#L337-L346)列出补丁顺序后即返回，尚未逐项核对实际应用结果。Format 2 的[内核入口](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/scripts/unixnu/kernel.py#L284-L290)调用准备函数并传递非空列表。[准备函数](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/scripts/unixnu/patches.py#L55-L66)在需要重建输入时按顺序调用 [Git 辅助函数](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/scripts/unixnu/util.py#L78-L79)，参数等价于 `git -C <工作目录> apply <文件>`。没有要求重新计算片段长度或忽略空白。列表非空时不进入[旧脚本的补丁循环](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/scripts/build-xnu-4k-baseline.sh#L46-L47)。以上均为静态阅读，没有执行上游脚本。

## 同一处偏差的三种数字

独立计数器逐行只读取片段标记，重新计算 22 个条目、95 段的源行数和目标行数。95 段的片段长度均与正文一致。只有第 146 项第 22 段的新旧行坐标未满足本地要求。该段涉及异常路径，本次只核对计数和先前已取得的命中位置。

|量|数值|含义|
|---|---:|---|
|前一段在同文件净增的行数|13|前段源 6 行、目标 19 行|
|按原坐标推算的新行|2668|2655 加 13|
|新行实际标注|2667|比推算少 1 行，触发严格拒绝|
|先前指纹核对的唯一命中位置|2660|相对新行提示偏移 −7|
|扣除前一段增量后反推的位置|2647|相对原始坐标偏移 −8，成因仍未确定|

该段自身的旧 6 行、新 11 行都与标注一致。第 18 段另一处重复上下文有两个命中点 1968 和 1995，1995 正好是新行提示，所以按本机 Git 的搜索规则应先命中 1995。这个推论只对所检查的子集成立。

## Git 的匹配条件

本机 Git 为 2.55.0.windows.2。已用本机版本信息核对同一提交的 [apply.c](https://github.com/git-for-windows/git/blob/c8dff95af823bd04181a583c03f3fbb954551c30/apply.c)。它分别解析[原行号、目标行号与长度](https://github.com/git-for-windows/git/blob/c8dff95af823bd04181a583c03f3fbb954551c30/apply.c#L1566-L1577)，对[正文计数不合](https://github.com/git-for-windows/git/blob/c8dff95af823bd04181a583c03f3fbb954551c30/apply.c#L1879-L1888)单独报错。对于有首尾上下文的内部片段，Git 将[目标起始行设为搜索起点](https://github.com/git-for-windows/git/blob/c8dff95af823bd04181a583c03f3fbb954551c30/apply.c#L3123-L3148)，然后[先检查该处，按距离向两侧搜索](https://github.com/git-for-windows/git/blob/c8dff95af823bd04181a583c03f3fbb954551c30/apply.c#L2869-L2900)。等距时先查后面的行。默认上下文限额见[初始化](https://github.com/git-for-windows/git/blob/c8dff95af823bd04181a583c03f3fbb954551c30/apply.c#L118)，这里未放宽上下文。

因此，能找到完整前文时，部分行号平移可以被接受。上游没有在上述内部片段定位逻辑中使用本项目的“新行等于旧行加此前净增量”硬性判定。文件边界、已修改区间重叠、其他片段失配、Git 版本与实际工作树差异仍可能使整体失败。

## 隔离的真实 Git 对照

只取[第 122 项计数声明的原始文件节](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/window-memory-excluded-ranges.patch#L24-L38)，截取连续字节后核准 SHA-256，通过标准输入交给 `git apply --check --verbose -`。该节和问题段都有 6 行前文，前后各 3 行，目标长度不同。没有拼接、重写或保存补丁。临时对照只使用 [vm_unix.c 的 6 行声明](https://github.com/apple-oss-distributions/xnu/blob/ac9718fb1af618d5ce8678d0dc6e8a58f252216f/bsd/vm/vm_unix.c#L3364-L3369)与合成填充。

|对照|实际结果|
|---|---|
|唯一匹配偏移 0、−92、−8、−7、−1、+1|6 次全部返回 0，−92 与第 122 项原先观测相符|
|两处等距匹配，偏移 −9 和 +9|选择 +9|
|两处不等距匹配，偏移 −7 和 +11|选择 −7|
|替换一个上下文行|返回 1，明确拒绝|

检查前核对启动程序与实际 Git 文件的摘要、版本和源码提交，隔离外部 Git 配置，确认临时目录不属于任何仓库。每轮复核临时文件内容、时间和目录清单不变，退出时移除临时对照。实际对照只验证上下文偏移与缺失，不直接验证第 146 项两段之间的坐标差异。

## 复跑

```powershell
python -B -m unittest discover -s tests -p 'test_kernel_*.py'
python -B tools/kernel_gitcheck.py
python -B tools/kernel_gitcheck.py --sources
python -B tools/kernel_gitcheck.py --git-check
python -B tools/kernel_gitcheck.py --git-check --require-clean
```

前两条可脱离 refs 运行。第三条只查已锁定源码和元数据。第四条额外进行真实 Git 只读对照，可加入主机测试。最后一条保留原严格门槛，本次预期返回 2。输入、工具版本或对照不符合时，结果为 invalid，退出码也为 2。
