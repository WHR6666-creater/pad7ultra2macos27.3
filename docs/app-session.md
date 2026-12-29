# O80 日常应用的离线核对

本模块为小米 Pad 7 Ultra 12 GB + 512 GB 的原生 arm64 macOS 27.3 正式版 26C62 准备 10 项检查。[离线报告](../reports/app-session/summary.md)来自两轮自造记录。当前没有实机结果，无法据此判断 Word、ChatGPT、Codex 或 Clash 可用。

检查器只读固定文件。它没有启动应用、连接设备、发送消息、获取权限、切换代理或改动系统的功能。后续涉及实机、账号、联网和权限的操作仍需单独授权。

## 在工程根目录复测

```powershell
python -B -X utf8 tools/app_session.py --check-assets
python -B -X utf8 tools/app_session.py --demo
python -B -X utf8 -m unittest discover -s tests -p 'test_app_session*.py' -v
```

三个命令仅用 Python 标准库。样本核对和合成回放成功时退出码为 0。两轮合成回放只验证文件匹配、步骤先后、状态关联和结果判定。`device_verified` 始终为 `false`，`device_result` 始终为空。每条记录按一次观察交给原 [33 项验收检查](../tools/acceptance.py)做内存内格式校验，随后丢弃，不写入原报告。

## 三份自编材料

| 公开原件 | 复测依据 |
| --- | --- |
| [湖畔阅读笔记 DOCX](../fixtures/app-session/lake.docx) | 三页标题依次是“清晨的水色”“午后的风向”“傍晚的回声”。每页含一张图、一张原生表格和一处补记。第二、三页采用段前分页。无宏、无外部关系。 |
| [湖畔阅读笔记 PDF](../fixtures/app-session/lake.pdf) | 固定三页，内嵌 Noto Sans SC 中文字体子集。三张图的数值依次是 4、7、5 和 8、5、3 以及 3、6、9。每页都有可提取的中文和一幅栅格图。 |
| [纯文本示例工程](../fixtures/app-session/workspace/notes.txt) | 目录里仅允许这一份 UTF-8、LF 换行的公开样本。没有脚本或用户工程。 |

Word 的中文输入检查使用一次性工作副本。第一页“补记”下的整行下划线替换为“湖畔微风，水面平静。”，其余内容保持原样。编辑段落摘要取这十个字符的 UTF-8 字节，不加换行。全文提取按正文 XML 中所有 `w:p` 的顺序，包含表格单元格，合并每段的 `w:t`，跳过空段，段间插入一个 LF，末尾不加换行。摘要在 [JSON 报告](../reports/app-session/summary.json)的 `sample` 中。保存后的 DOCX 文件字节会因软件版本和时间变化，因此对照同次保存和重开时的文件摘要，同时单独核对全文、三页位置、字体和图表。

主机用本地文档排版库检查了 DOCX 三页的图文，用 PDF 渲染库检查了 PDF 三页的中文字形、图表和提取结果。实际 Word 的分页、苹果字体替换、输入法、触控及显示效果仍需实机观察。

## 每项的成功和失败条件

| 原验收项 | 一轮需要的证据 |
| --- | --- |
| `word_zh_input` | 同一工作副本第一页的组合输入、选词、提交、标点、段落编辑和光标位置，编辑段及全文摘要均匹配。 |
| `word_save` | 同轮中文输入完整，工作副本一致。保存、关闭、重开顺序正确，磁盘摘要匹配且与原件不同，全文、页数、标题位置、字体和图表保持。 |
| `pdf_zoom` | 从第一页 100% 连续到 150%、200%，核对字形和图像。页序 1→2→3→2→1，恢复 100% 并返回同一位置。 |
| `chatgpt_login` | 仅核对隔离测试会话中的明确同意、授权登录、退出、重启后会话连续和环境恢复。 |
| `chatgpt_message` | 同轮登录记录完整。仅用一次性随机标记把测试发送与回复配对，另核对清理和恢复。禁止录入内容、账号或凭证。 |
| `codex_cli` | 隔离副本中的本地结果正确，退出码是整数 0，文件未变、没有越界并已清理。 |
| `codex_desktop` | 隔离工程和任务视图对应，公开文件匹配，视图与文件均恢复。CLI 表现独立计数。 |
| `computer_use` | 同轮桌面记录完整。事前拒绝、范围可见、明确同意、仅访问指定样本、撤销后再次尝试被拒均分别留痕。仅有授权或撤销开关的记录不足。 |
| `clash_system_proxy` | TUN 保持关闭，只有代理状态变化。另有代理实际生效和预期流量记录。结束后代理、路由与 DNS 全部恢复。 |
| `clash_tun` | 系统代理保持关闭，单独核对隧道、路由、DNS 效果和恢复。本样本专测路由与 DNS 均发生变化的情形，DNS 沿用原设置的模式不能据此判定。 |

## 以后接收已脱敏记录

准备本地普通目录，按下列结构放置已获授权的脱敏导出和上述三个公开原件的逐字节副本。测试工作副本、个人原件和原始日志均留在外部。检查器只接收 `app-session.json` 和三份固定名称的样本。每个输入不超过 2 MiB，不接受链接、重解析点、网络共享或任意文件名。`workspace` 下有其他项目时拒绝本轮核对。

```text
<本地目录>/
  app-session.json
  lake.docx
  lake.pdf
  workspace/
    notes.txt
```

```powershell
python -B -X utf8 tools/app_session.py --input-dir '<本地目录>' --sha256 '<独立保留的 64 位小写十六进制摘要>'
```

`--sha256` 对应交付方独立保留的 `app-session.json` 原始字节 SHA-256。缺少摘要、记录损坏、混用来源、字段不在白名单或复制品变化，退出码为 1。输入结构有效时退出码仍为 2，表示待人工复核。此时查看 `cases[].issues`，空列表仅代表该项离线一致。程序仅向标准输出返回筛选后的结果，不打印路径、私有日志摘要、会话标记或原文。

### 记录约定

- [空白模板](../fixtures/app-session/template.json)没有观察。完整结构见[两轮合成示例](../fixtures/app-session/synthetic.json)。正式脱敏导出使用 `kind=observation`。合成示例的设备、固件、应用、轮次、范围、日志和配对标记不能移用。
- `target` 与 `protection_policy` 固定。`unit_tag` 是为同一台设备随机分配的匿名标记。固件和六个应用包的 SHA-256 在本批次内固定，切换版本需另外记录。不得录入序列号、用户名、账号、消息、密钥、网络地址、代理配置或屏幕截图。
- 单批 1 至 16 轮，每轮的 `round_id` 唯一，`at_utc` 格式为 `YYYY-MM-DDTHH:MM:SSZ`。每个 `events` 列表保留发生顺序，`at_ms` 从本轮开始计时，跨项严格递增，单轮最多六小时，不得重叠。`check` 和 `value` 的白名单及顺序见 [plan 函数](../tools/app_session.py)。未观察到的结果填 `null`，不得用 `false` 代替缺失值。
- 每项每轮至多一条，`log_sha256` 对应独立的脱敏证据片段，不得复用。`scope_tag` 是一次性测试范围标记。同一轮里 Word 输入与保存、ChatGPT 登录与测试消息、Codex 桌面与 Computer Use 各自共用一个范围。其他项使用不同范围，换轮后全部重新分配。
- `before` 与 `after` 中各状态使用匿名等价标记，同轮同一字段的同一状态使用相同标记。Clash 另有 `during`，分别观察 `proxy`、`routes`、`dns`。不同字段不共用标记。两项网络检查必须从同一初始状态出发，上一项未恢复会阻断下一项。标记均为随机的 64 位小写十六进制串，禁止直接记录配置或由敏感值生成摘要。
- `binding` 和 `trace_sha256` 分别由 [binding 和 trace 函数](../tools/app_session.py)计算。前者绑定机型、构建、设备、固件、应用、轮次、用例和公开样本，后者覆盖除自身外的整条记录。序列化使用 [os_records.encode](../tools/os_records.py) 的 UTF-8 结果。摘要帮助核对一致性，无法认证证据采集者或证明动作确实发生。
- 全部轮次均须保留。每项至少两轮一致，且没有遗漏、失败、错序或恢复异常时才标为 `consistent`。一次失败不能被后来的成功冲销。原始数据的真实性、同机绑定、授权和实机表现都由人工独立复核。

## 可选的样本维护

常规复测直接使用随附文件。仅维护样本时才需要 [生成脚本](../tools/app_session_documents.py)。用已有 fontTools 的环境执行 `--subset` 并指定本地允许嵌入的 Noto Sans SC 可变字体，用已有 python-docx、Pillow、lxml 和 ReportLab 的环境执行 `--documents`，再用 PyMuPDF 环境执行 `--check`。中间文件保存在 `build/app-session`。字体或库版本变化可能改变文件摘要。更新前需人工复核打印布局、提取结果与固定摘要。`python -B -X utf8 tools/app_session.py --make-examples` 仅重新发布自造记录、模板和合成报告，不读取实机材料。
