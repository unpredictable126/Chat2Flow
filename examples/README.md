# 示例导航

这些对话、项目名和输入均为合成材料。进入仓库根目录后，在 PowerShell 中选择一个目录。所有命令均可离线运行，导出目录需使用新路径。

| 目录 | 适合什么任务 | 从哪里开始 |
|---|---|---|
| [build-review](build-review/flow.json) | 按测试摘要给构建建议 | flow.json、holdout.json |
| [repo-watch](repo-watch/flow.json) | 仓库动态与失败提醒预览 | flow.json、new-input.json |
| [release-notes](release-notes/flow.json) | 整理周报草稿的指引 | flow.json、conversation.md |
| [paper-lab-report](paper-lab-report/flow.json) | 论文阅读与实验报告，区分作者结论和实测 | [手工验收练习](paper-lab-report/manual-check.md) |
| [change-review](change-review/flow.json) | 代码审查建议，核对优先级和行数边界 | new-input.json、holdout.json |

## 导入与审核

以下以实验报告为例，先从选定对话生成草稿，再查看原话和规则取舍。草稿需要人工整理，随附 flow.json 已整理好，可直接验证。

~~~powershell
.\c2f.cmd draft .\examples\paper-lab-report\conversation.md --name paper-lab-report
.\c2f.cmd review .\.chat2flow\paper-lab-report\flow.json --html .\.chat2flow\paper-lab-report\editor.html
.\c2f.cmd review .\examples\paper-lab-report\flow.json
.\c2f.cmd check .\examples\paper-lab-report\flow.json --source .\examples\paper-lab-report\conversation.md
~~~

按[练习中的材料和清单](paper-lab-report/manual-check.md)核对报告。指引型只检查结构和证据，报告内容需人工验收。

## 自动判断与导出

~~~powershell
.\c2f.cmd check .\examples\change-review\flow.json --source .\examples\change-review\conversation.md --cases .\examples\change-review\holdout.json
.\c2f.cmd run .\examples\change-review\flow.json .\examples\change-review\new-input.json --explain
.\c2f.cmd build .\examples\change-review\flow.json --source .\examples\change-review\conversation.md --cases .\examples\change-review\holdout.json -o .\dist
.\c2f.cmd check .\examples\build-review\flow.json --source .\examples\build-review\conversation.md --cases .\examples\build-review\holdout.json
.\c2f.cmd check .\examples\repo-watch\flow.json --source .\examples\repo-watch\conversation.jsonl --cases .\examples\repo-watch\holdout.json
~~~

预期检查和导出退出码为 0。run 输出本地建议和命中规则，导出不会安装 Skill。macOS 和 Linux 可将 `.\c2f.cmd` 换成 `python3 c2f.py`。再次导出时换一个输出目录。
