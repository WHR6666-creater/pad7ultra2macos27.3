# 系统版本静态核对

主线选择器 macos-27 在所锁目录中命中 macos-27.3-26C5035r。当前状态为 **blocked**。以下值取自本地源文件，未执行上游脚本或读取系统镜像。

| 配置来源 | 最终配置版本 | 构建号 | XNU 源码 |
| --- | --- | --- | --- |
| jinghu | 27.3 | 26C5035r | 12377.121.6 |
| violin | 27.3 | 26C5035r | 12377.121.6 |
| 一加 v0.15.0 | macOS 27.3 | 26C62 | xnu-12377.121.6 |
| 一加 v0.17.0 | macOS 27.3.1 | 26C91 | xnu-12377.121.6 |

jinghu 按 arm64e 层读取，arch.page_size 为 4096 字节。该字段只代表当前配置，正式版的页大小仍待产物和运行记录确认。
violin 默认选择 ipados-27.0.1-24A446，表中仅列显式选择 macOS 后的结果。

主线的 os.xnu_revision 为 ac9718fb1af618d5ce8678d0dc6e8a58f252216f，os.abi 列表共 0 项。相同的源码提交无法证明补丁、导出符号、组件接口与目标用户空间匹配。各组件 gitlink 见 JSON，仍缺独立的二进制 ABI 核对与实际系统版本记录。

一加两版只读 pins/apple.lock.toml 与 pins/kernel.lock.toml 的版本字段。它们不参与目标板的配置解析。

## 当前阻断项

- abi.review_required
- artifact.not_supplied
- board.inspection_only
- ipsw.target_not_confirmed
- profile.abi_evidence_missing

## 源码锁定

- UniXNU/UniXNU@HEAD · 988d8affbe863b62a4101cef5164b8acfd1e555e
- liang1228/UniXNU-xring-o1-common@parent:feeds.toml · 42939304126d8d211d0a5f234c2f0ec7cd6487be
- liang1228/UniXNU-violin@HEAD · a098e1f93b9424e20e7449a4d91c9d0248af3c5b
- yzddmr6/onepluspad-2pro-macos@refs/tags/v0.15.0 · c5dee36fa8637bc6b558168fc0609f5ae8750547
- yzddmr6/onepluspad-2pro-macos@refs/tags/v0.17.0 · 8ba1bacd308cd8c9f370867ffa0f331450a854c4
