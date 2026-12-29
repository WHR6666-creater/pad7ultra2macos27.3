# 26C62 只读解析样例

小米 Pad 7 Ultra O80、XRING O1、12 GB + 512 GB 的 [独立板描述](../boards/jinghu/inspection-26C62/board.toml) 已通过真实 UniXNU Format 2 的主机解析。**正式版配置能选中，仍无法证明目标系统已构建或启动。** 原 [板级检查配置](../boards/jinghu/board.toml) 和原始依赖锁保持不变。

## 已核对的结果

| 检查项 | 主机观察 |
| --- | --- |
| 完整选择器 | `macos-27.3-26C62` |
| 合并后的版本与构建号 | `ipsw.version = 27.3`、`ipsw.build = 26C62` |
| 系统目标 | `arm64e`、`macosx` |
| `package.defconfig` | `jinghu_26C62_inspection_defconfig`，没有通用 `kernel.defconfig` 回退 |
| 保护机制 | `example = true`，解析器主动拒绝对该示例继续构建 |
| 移植记录 | [13 个区块](../boards/jinghu/inspection-26C62/porting.toml) 通过结构校验 |
| 实际制品的 ProductVersion 和 ProductBuildVersion | 均未核验 |
| O80 运行期构建号和 ABI | 缺少目标板证据，保持阻断 |

[上游选择逻辑](https://github.com/UniXNU/UniXNU/blob/988d8affbe863b62a4101cef5164b8acfd1e555e/scripts/unixnu/profiles.py#L19-L43) 会根据可见系统目录解析缩写。最新主线的完整正式版选择器缺失，短名 `macos-27` 和 `macos-27.3` 均会命中测试版。社区候选目录同时有两种构建，两种短名都会因歧义失败。样例仅允许完整名称，拒绝将测试版或 27.3.1 作为替代。

[上游配置入口](https://github.com/UniXNU/UniXNU/blob/988d8affbe863b62a4101cef5164b8acfd1e555e/scripts/unixnu/config.py#L154-L213) 在只读 `status` 路径上接受显式系统选择，按映射选中对应的 defconfig。主机调用不运行 `release`、`defconfig`、构建或封包命令。模拟时不读取旧设备工作目录中的配置状态。

## 页大小与配置覆盖

| 输入 | 上游页大小函数的返回值 |
| --- | --- |
| 默认映射的 [检查文件](../boards/jinghu/inspection-26C62/configs/jinghu_26C62_inspection_defconfig) 仅含注释 | 从架构继承 4096 字节 |
| 单独提供 [16 KiB 探针](../boards/jinghu/inspection-26C62/configs/jinghu_26C62_16k_probe_defconfig) | 16384 字节 |
| 合成输入将架构设为 16 KiB，同时显式关闭 16 KiB 开关 | 4096 字节 |

后两条仅测试 [配置优先级](https://github.com/UniXNU/UniXNU/blob/988d8affbe863b62a4101cef5164b8acfd1e555e/scripts/unixnu/config.py#L121-L150)，未写入默认映射。实机页大小还需与 O80 的内核、引导与组件逐项核对。

## 复跑方法

在工程根目录执行以下命令。前两项使用 [静态证据](osdelta.md) 与独立样例，不依赖源码缓存。后两项还需本地已锁定的源码和补充锁。

```powershell
python -B -m unittest discover -s tests -p test_release_dry.py -v
python -B tools/release_dry.py --report
python -I -B -X utf8 tools/release_dry.py --reviewed --report
python -I -B -X utf8 tools/release_dry.py --reviewed --require-target
```

最后一项预期退出 2，表示原生目标依然受阻。无源码的检查只写 [offline.json](../reports/osdelta/dry/offline.json)。使用真实解析器的检查独立写入 [format2.json](../reports/osdelta/dry/format2.json)。无效输入触发非零退出，带 `--report` 时替换当前模式的旧结果。

## 解析边界

[本地工具](../tools/release_dry.py) 仅调用此前已审阅的 `988d8affbe86` 主线代码。进入解析前核对原锁、脚本 SHA-256 和三个 Git 树的对象编号，六个解析脚本及组件目录在旧主线、新主线、社区候选间一致。脚本执行限于独立 Python 进程，解析期阻断网络、外部进程和文件写入。只将 [候选正式版配置](https://github.com/myendless1/UniXNU/blob/bc32834191fd5708b6c8b925cc5646bff9af4aaf/profiles/os/macos-27.3-26C62/profile.toml#L1-L40)、同树 arm64e 配置、锁定的玄戒 SoC 描述与检查板作为数据输入，不导入 fork 代码。

[设备树](../boards/jinghu/inspection-26C62/dts/jinghu.dts) 仅描述 O80 身份，没有物理地址、内存声明、IRQ、时钟或 GPIO。样例不含系统镜像，也没有可用的存储和引导资源。运行期版本、制品摘要、本板组件 ABI 和实机内存交接仍需各自独立的证据。
