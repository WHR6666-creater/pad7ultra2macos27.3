# 版本、ABI 与日常验收

## 本轮结果

- `reports/os/profiles.md` 和 `profiles.json` 记录本机源码锁与静态解析。按 `--os macos-27` 选择时，jinghu 与 violin 的配置均指向 27.3 / 26C5035r 测试版。显式请求 26C62 在所锁主线中无匹配项。jinghu 的 example 标志仍开启，产物和独立 ABI 观测均缺失，正式版保持 blocked。新增的[独立解析样例](release-dry.md)可以显式命中社区分支 26C62，构建条件仍不满足。
- `reports/os/latest.json` 保留目标候选检查，工程内的合成结果由 `reports/os/latest-synthetic.json` 独立索引。合成的旧 profile 名覆盖到 26C62 可以通过元数据一致性检查，详见 `reports/os/synthetic/27.3-26C62/27.3-26C62/gate.json`。这里的对照数据由本工程自行构造，与真实二进制无关。
- `reports/acceptance/acceptance.md` 和同名 JSON 含 33 项独立验收标准及 3 张功耗观测表。全部是 planned，阻断原因为缺乏实机证据。校验器只读指定的本地文件，无设备、账户或 VPN 操作入口。

## Windows 本地复核

从工程根目录运行，使用 Python 3.11 及以上标准库。下列顺序会把最后一次系统版本报告留在实际板级检查结果。

```powershell
python -m unittest discover -s tests -p "test_os_*.py" -v
python -m unittest discover -s tests -p "test_acceptance*.py" -v
python tools/os_gate.py --input fixtures/os/synthetic-manifest.json --system-version fixtures/os/synthetic-SystemVersion.plist --abi fixtures/os/synthetic-abi.json
python tools/os_profile.py --os macos-27.3-26C62
python tools/os_profile.py --os macos-27
python tools/acceptance.py
```

本轮版本测试 23 项、验收测试 11 项，合计 34 项通过，失败和跳过均为 0。已修复 Windows 清单 CRLF 导致的 profile 路径识别失败并加入回归。合成样本命令退出 0。显式请求当前缺失的 26C62 配置退出 3。静态读到测试版后退出 2。验收表格式检查退出 0。缺少本地 refs 时，前两组单元测试及两个纯夹具检查仍能运行。

## 两个独立的版本检查

1. `tools/os_profile.py` 只检查锁内主线 macOS 目录及本任务选定的两块 O1 板。按 `repo-lock.json` 中的提交定位文件，复核其 SHA-256 和 SoC feed。对应依据为 UniXNU 提交 `988d8affbe863b62a4101cef5164b8acfd1e555e` 的 `scripts/unixnu/profiles.py`（resolve_os、load）及 `config.py`（Context）。独立实现仅读取 arch、soc、os、board 四层中相关字段，应用所选 os_overrides 及 remove，检查 ipsw.version、ipsw.build、payload.runtime.build 和预链接摘要继承。此工具未执行第三方脚本，不处理任意自定义设备 profile 或生成启动配置。对照材料只读取一加两版公开锁文件，来源与提交详见报告。主线和 violin 根目录许可证均标为 BSD-2-Clause-Patent，代码独立编写。
2. `tools/os_gate.py` 核对标准化清单、用户有权提供的独立 SystemVersion.plist 以及 ABI 观察记录。字段和最小样例见 `fixtures/os/`。解析值与产物的 ProductVersion、ProductBuildVersion 都要分别命中 27.3、26C62，比较版本 26C91 和测试版 26C5035r 一律阻断。每个记录的 arch 表示 ABI 架构，arm64 与 arm64e 不混用。操作系统层的 arch.page_size 当前为 4096，仅是测试版的层配置，正式版需重新核对。
3. ABI 清单必须给出 kernel 和 required_components 中每个成员的接口标识、二进制摘要、证据来源代号、构建号、架构和页大小。观测来源代号需不同，其他字段必须一致。此处核对的是清单和独立观测记录，两个来源名称不能证明实际独立性。工具不读取或鉴定二进制，不能单凭摘要证明符号导出、KPI、布局或预链接可用。只有人工复核过的完整组件清单才适合作为正式输入。禁止将模拟记录改标为实测。
4. 检查结果按输入性质、解析版本构建号、产物版本构建号分目录，cache_key 还包含三个原始输入摘要的组合。工具不复用任何构建缓存。出现格式错误时重新发布 blocked 结果及 latest 指针，避免把旧结果当成当前状态。合成结果不会授予启动权限。

## 验收记录约定

`fixtures/acceptance/template.json` 是空表。使用 `--input`、`--out` 传入单独记录与输出目录。正式观测和脱敏日志只能在另行授权后提供，并保存在 Git 忽略的 `private/` 或 `reports/private/` 内。每次输入最多 2 MiB。不要填序列号、账户名、令牌、文件路径或会话内容。程序拒绝结构之外的字段，字段内的脱敏仍须人工保证。

- kind 允许 template、synthetic、observation。target 固定 O80，12 GB + 512 GB、XRING O1、ARM64 原生 XNU 和 27.3 / 26C62。protection_policy 固定 oem_unchanged。
- observations 每项使用报告中的 case 代号、observed（met、not_met 或 inconclusive）、正整数 repetitions 及来源字段。来源字段为 at_utc（如 2026-01-02T03:04:05Z）、log_sha256 和 firmware_sha256。摘要只作索引。每一项都要复核实际脱敏日志、固件和目标机型，记录只进入待复核状态。结果冲突、缺少重复观测会单独标出。
- power 每行包括上述三个来源字段，以及 template 中全部观测字段。小米原装 120 W 的端口按实际型号填写。华为 100 W 融合口分别记录 USB-A 与 USB-C。型号、线材、协议及档位用不含个人信息的短代号。数值缺失写 unknown，电池端功率为正表示充入、负表示放电。输入端功率只按同次记录的电压乘电流估算，不推断协议或电池端功率。不得更改温控、保护或协商策略。
- 验收工具退出 0 仅表示记录结构有效，输出 device_verified 始终为 false。退出 2 表示记录格式无效。它不根据任何单项记录推定其他项目成功。
