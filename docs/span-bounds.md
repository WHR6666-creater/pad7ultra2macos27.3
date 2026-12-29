# 12 GB 机型的内核起点偏移与窗口上界

[主机逐项结果](../reports/memory/budget/offset-native.md) · [分布和摘要](../reports/memory/budget/offset-native.json) · [板级 C 代码](../drivers/handoff/JinghuSpan.c) · [声明](../drivers/handoff/JinghuSpan.h) · [独立实现和回放](../tools/span_bounds.py) · [边界测试](../tests/test_span_bounds.py)

## 为什么需要再看起点

静态算例按 16 KiB 页有 **9.30802917 GiB**。它保留四段 Bank0，排除未证实的区域和 Bank2，假设内核虚拟起点在 32 MiB 块中的偏移为零。这个假设恰好对齐了自动窗口的上边界。真机偏移未知。以下只观测偏移对静态候选的影响，不能据此推断启动成功率。

[DarwinBoot 的实际调用](https://github.com/UniXNU/DarwinBoot/blob/e27fa7b0708023282b7bc9850e2b913efe96b51c/DarwinBootPkg/Driver/DarwinBoot.c#L1162-L1215)向自动窗口函数传入 32 MiB 的块长。[高区扫描](https://github.com/UniXNU/DarwinBoot/blob/e27fa7b0708023282b7bc9850e2b913efe96b51c/DarwinBootPkg/Driver/MemoryWindow.h#L443-L505)将跨度向外取整。[实际起点](https://github.com/UniXNU/DarwinBoot/blob/e27fa7b0708023282b7bc9850e2b913efe96b51c/DarwinBootPkg/Driver/MemoryWindow.h#L165-L214)则还要叠加内核的块内偏移。连续首段足够不保证整个窗口符合本地声明的 DRAM 上限。选定静态布局中 8,000 MiB 的自动跨度在零偏移时恰好到达上限。非零偏移需要额外处理。真实加载器也可能走不同的路径，不能推断其一定会回退或一定会失败。

## 只允许减少的局部方案

1. 由调用方提供已选起点、主区内一段候选、物理范围、页长、请求跨度和已用布局长度。板级函数只输出大小。输入越界、无符号溢出、首段不完整、与本地 16 KiB 入口对齐要求不符时拒绝。4 KiB 页的其他偏移保留为不支持，不能据此排除其他加载器实现。
2. 将请求上限限制在起点到物理区末尾的距离内，向下对齐到 [2 MiB 的合法步长](https://github.com/UniXNU/DarwinBoot/blob/e27fa7b0708023282b7bc9850e2b913efe96b51c/DarwinBootPkg/Driver/WindowSize.h#L4-L9)。不改变起点，不扩展任何范围。用相同的原始输入重新核对位置排名、连续首段、排除表和窗外表。头部预留取跨度的 1/64 和 32 MiB 中较大者，再与已用布局一起向上对齐至 16 KiB。本次 128 MiB 载荷为人为设定。8,000 MiB 跨度需要 253 MiB 首段，8 GiB 对照则需要 256 MiB。
3. [候选第 146 项的低区逻辑](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/patches/xnu-12377/window-outside-memory-adoption.patch#L345-L423)只考虑在主窗口下方的整段，扣除另行保留并按页收缩。低区映射范围按一张末级页表可覆盖的长度对齐。主窗口起点落在该粒度内部时，映射上界会被向下截短。本地检查器要求所有参与核算的整页都有覆盖，因此将多出来的低区尾端继续保留。如果真的有设备记录，不能补写保留证据或直接改表。原补丁的[独立行号差异](kernel-memory.md)仍未消除。
4. 在两种页长下分别核对 4 槽和 64 槽。槽位数都是测试条件。4 槽时，Bank0 四段比主区起点前的碎片大，恰好优先留下。64 槽时，额外碎片也可能出现在表里。只在 4 KiB 页的模型中，起点前的一部分能完整覆盖 2 MiB 粒度。16 KiB 页的覆盖粒度为 32 MiB，保守核对不新增可用页。窗口上方的尾部均不计入低区。
5. 所有 8,192 组组合均与 DarwinBoot 的实际窗口头文件、两套 Windows C 库的交接和低区核算接口对照。另以闭式公式检查结果。未由此产生可下发的启动参数、内存表或 DTB。合成记录把接管页数设为零，专门验证候选和实际接管的区别。没有修改上游代码或接入任何固件服务。

## 对接近 10 GB 目标的意义

16 KiB 页模型在保留四段 Bank0 后，静态形状为 **9.961 至 9.994 GB**，即 **9.277 至 9.308 GiB**。假设完整扣掉本轮模拟首段，余下 **9.696 至 9.729 GB**，即 **9.030 至 9.061 GiB**。这两组都是条件算例。未复用初始预留，部分初始占用可能随后释放，真实载荷也可能更大。十项动态请求何时生效、最终物理归属和实际管理页均未知。不能在第二组基础上机械再减全部动态请求或页表估算。

实际核对还需要同一次启动的虚拟起点余数、最终 DRAM 边界、连续首段长度、自动窗口和实际选择、最终描述符及窗外保留清单。主机结果不能授权采集、启动或刷写。详见[同次交接](boot-session.md)、[动态池](../reports/memory/dynamic/pools/summary.md)和[VM 计量](vm-display.md)。

## 复跑

本地源码对照需要先生成主机和 UEFI 对象。前两条不需要编译器。

```powershell
python -B -X utf8 -m unittest discover -s tests -p test_span_bounds.py
python -B -X utf8 tools/span_bounds.py
python -B -X utf8 tools/span_bounds.py --native
```

## 补充随机对照

另用种子 8051262 检验 32,768 组数值输入。MSVC、Clang 两份实现的状态码逐项一致。成功组与独立 Python 算法的四项输出相符，拒绝组未留下部分结果。共 20,195 组满足算术条件，12,573 组按设计拒绝。这些数量单列，不合入总回归的单元测试数。以下为在工程根目录使用的复算命令，依赖已在工程内编译并核过摘要的本地主机库。

```powershell
@"
from tools import span_bounds as s
import random
from collections import Counter
s.boot.host.verify_artifacts()
libs=tuple(s.bind(x) for x in s.boot.host.libraries())
rng=random.Random(8051262)
by=Counter()
for i in range(32768):
    p=rng.choice((4096,16384))
    low=rng.choice((0,4*s.G,8*s.G,1<<62,1<<63)) + rng.randrange(32)*p
    dram=rng.randrange(256,32768)*s.M
    start=low+rng.randrange((dram-1)//16384)*16384
    start-=start%16384
    n=rng.randrange(128,8193)*s.STEP
    whole=(low+dram-start)//4096
    run=rng.choice((whole, rng.randrange(1,whole+1)))*4096
    data=[p,low,dram,start,run,start,n,rng.randrange(1,32000)*16384]
    if i%3==0:
        j=rng.randrange(8)
        data[j]=rng.choice((0, 2**64-1, data[j]-1 if data[j] else 1, rng.getrandbits(64),data[j] ^ (1<<rng.randrange(64))))
    data=tuple(data)
    try:
        out=s.bounds(data)
    except ValueError:
        out=None
    ret=[s.call(fn,data,out) for fn in libs]
    assert ret[0]==ret[1]
    by[ret[0]]+=1
print('differential 32768 on',len(libs),'builds',sorted(by.items()))
"@ | python -B -X utf8 -
```
