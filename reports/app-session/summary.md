# 日常应用离线回放

这是两轮自造记录。主机仅核对固定样本和事件关系，实机结果为空。未打开应用、登录、发送消息、授权或切换网络设置。

| 检查项 | 对应的原验收标准 | 一致的合成轮次 | 实机状态 |
| --- | --- | ---: | --- |
| word_zh_input | Word 中文组合输入、选词、标点与段落编辑无错位 | 2 | 待核 |
| word_save | 本地测试副本保存并重开，核对中文、字体及分页 | 2 | 待核 |
| pdf_zoom | 论文 PDF 连续缩放、翻页与返回原页，检查文字和图像 | 2 | 待核 |
| chatgpt_login | ChatGPT 桌面版独立核对授权登录及重启后的会话状态 | 2 | 待核 |
| chatgpt_message | ChatGPT 桌面版单独核对测试消息的发送与接收，不保留内容 | 2 | 待核 |
| codex_cli | Codex CLI 在隔离示例目录核对本地工作与退出状态 | 2 | 待核 |
| codex_desktop | Codex 桌面版可打开本地示例工程和任务视图 | 2 | 待核 |
| computer_use | 单独核对跨应用授权、可见操作范围及撤销后的拒绝结果 | 2 | 待核 |
| clash_system_proxy | Clash Verge Rev 单独核对系统代理生效与恢复记录 | 2 | 待核 |
| clash_tun | Clash Verge Rev 单独核对 TUN 路由、DNS 和关闭后的恢复记录 | 2 | 待核 |

## 自编样本

三页中文 DOCX 使用两个显式分页标志，三页 PDF 含嵌入的中文字体和三幅图。示例工作区只有一份纯文本。

| 样本 | SHA-256 |
| --- | --- |
| [lake.docx](../../fixtures/app-session/lake.docx) | df58bbe77a02f86efafab36637596724104d5f550639ba85b521b91fd30d71da |
| [lake.pdf](../../fixtures/app-session/lake.pdf) | f81da98e190fead201765a6547403eb7b1d0f0a9fbdd848c933550ef90478c62 |
| [workspace/notes.txt](../../fixtures/app-session/workspace/notes.txt) | 87662767cad04e49bb38dcc1bef25d44e2c5abcf025e6b608f82bcc4598efd5a |

操作限制和数据定义见[核对说明](../../docs/app-session.md)。
