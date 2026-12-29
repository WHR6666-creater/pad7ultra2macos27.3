# 12 月 29 日 GitHub 增量核对

2026 年 12 月 29 日复核原表 9 个 P0。对照 12 月 27 日的 10 个引用，一加取 v0.17.0 作为新旧分界。仅 MiCode 指定 dijun-v-oss，其余比较默认分支。原清单、原锁与本地板级配置保留。

| 项目 | 原提交 | 12 月 29 日提交 | 比较 |
|---|---|---|---|
| MiCode/Xiaomi_Kernel_OpenSource | 0b426219a9a2 | [0b426219a9a2](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/tree/0b426219a9a24b56c1593ebc84edb8a3f3b897b0) | 一致 |
| UniXNU/DarwinBoot | e27fa7b07080 | [e27fa7b07080](https://github.com/UniXNU/DarwinBoot/tree/e27fa7b0708023282b7bc9850e2b913efe96b51c) | 一致 |
| UniXNU/UniXNU | 988d8affbe86 | [71222d64edd2](https://github.com/UniXNU/UniXNU/tree/71222d64edd2abc26488368adf49898a08c5b0ed) | 变化 |
| ayyy7128/Mu-XringO1 | 4dccb88119fe | [d2056215c99d](https://github.com/ayyy7128/Mu-XringO1/tree/d2056215c99dee6fc2facd9a0a2dd2490889603b) | 变化 |
| ayyy7128/O1-WoA-Drivers | b3fec281e2fb | [b3fec281e2fb](https://github.com/ayyy7128/O1-WoA-Drivers/tree/b3fec281e2fbdb24ae8d24b7b5734ba7933235fc) | 一致 |
| ayyy7128/jinghu-linux | 592599bcb171 | [592599bcb171](https://github.com/ayyy7128/jinghu-linux/tree/592599bcb171bcc1840cb4dfe0aa0816c29fdad2) | 一致 |
| liang1228/UniXNU-violin | a098e1f93b94 | [a098e1f93b94](https://github.com/liang1228/UniXNU-violin/tree/a098e1f93b9424e20e7449a4d91c9d0248af3c5b) | 一致 |
| liang1228/UniXNU-xring-o1-common | 42939304126d | [42939304126d](https://github.com/liang1228/UniXNU-xring-o1-common/tree/42939304126d8d211d0a5f234c2f0ec7cd6487be) | 一致 |
| yzddmr6/onepluspad-2pro-macos | 8ba1bacd308c | [c19de4b5e850](https://github.com/yzddmr6/onepluspad-2pro-macos/tree/c19de4b5e850b762a1ce3d471b4d2b8133ddfad8) | 变化 |

## 影响

- Mu 的 LiveFDT 逻辑调整 Bank1 长度，不能凭此放行 Bank0 孔洞或高位 Bank2。
- 主线登记 [yanghoalin 的 O80 工程](https://github.com/yanghoalin/UniXNU-jinghu/tree/8fd49e15ecb4f781c9b8ce299a19310d1e54d314)。登记说明仅在主机验证，目标仍为 26C5035r。与本地同名工程分开存放。
- Issue #430 对应的四个分支另存。其 26C62 元数据来自 sheng 适配，不能代替目标板产物、ABI 或启动证据。
- 一加两个新标签的内存交接源码、测试、工具与内存相关补丁共 12 个路径在每版均与 v0.17.0 逐一同 blob。苹果输入清单只列 26C91。

| 一加版本 | 附注标签对象 | 解引用提交 |
|---|---|---|
| [v1.0.0](https://github.com/yzddmr6/onepluspad-2pro-macos/releases/tag/v1.0.0) | 54b89aafbf1b1caea909db38ba2e88a7b48cdd01 | 4c19514fc7847b5dd0d81e6828c0347e28923fb3 |
| [v1.0.1](https://github.com/yzddmr6/onepluspad-2pro-macos/releases/tag/v1.0.1) | 840bd1e0487a1dee9d44a90cd804c6bda0d5cf9f | c19de4b5e850b762a1ce3d471b4d2b8133ddfad8 |

## 复算范围

本次单列 13 个版本记录，共核对 104 个选读文件。相同内容跨版本分别核对。仅查看公开文本和树对象。树指针使用 git ls-tree，MiCode 仅核对必要设备树 include 的 GitHub API 对象编号。所有选读文件重算 Git blob 与 SHA-256。核验通过只表明与锁定内容一致。

运行 `python tools/refresh_20261229.py` 利用本地缓存复核锁定快照。加 `--fetch` 仅补取指定版本，不能用于追随浮动分支。
原始索引与基线锁仍可独立执行。详见 [逐项差异](index.json)。
