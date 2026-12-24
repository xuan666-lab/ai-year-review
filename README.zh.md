# ai-year-review

> English: [README.md](README.md)

把本机所有 AI 工具的聊天记录汇总起来，生成一份有结论、有证据的年度报告。输出单文件 HTML 和 PDF，适用于 **Claude Code** 和 **Codex**。

它回答的不是“我用了多少 token”，而是：

- 这一年精力去了哪里，重心怎么变的
- 哪类活交给哪个工具更容易做完
- 哪里在反复返工，哪些话说了一遍又一遍
- 接下来改什么：直接给出可以复制的规则、skill 和自动化

**三个最重要的发现**

![三张发现卡片依次发出，数字滚动计数](docs/cards.gif)

**通关记录**：把 token 换算成米，看看飞到了哪颗行星；再按真实数据点亮 8 枚徽章

![小火箭沿行星航线飞行，徽章逐枚点亮](docs/game.gif)

点开任意一枚，看它怎么算的、下一级还差多少：

![点开徽章后弹出浮层，徽章旋转落定并放光](docs/badge.gif)

**哪类活交给哪个工具更稳**

![各工具在不同工作类型上的完成率，以及每月占比](docs/tools.png)

**什么时候在用、放手多久、需求写多长**

![一周作息热力图、每月最长连续运行时间、需求长短与返工率](docs/collab.png)

以上是合成的示例数据。完整样例：[PDF](docs/sample-report.pdf)、[HTML](docs/sample-report.html)（下载后用浏览器打开，能看到动效）。PDF 是静态的；系统开了“减少动态效果”时，网页也不播放动画。

## 安装

需要 Python 3.10 以上和 [uv](https://docs.astral.sh/uv/)。自动转 PDF 需要 Chrome 或 Edge；没有的话，用浏览器打开 HTML 再打印。

**Claude Code**

```bash
git clone https://github.com/xuan666-lab/ai-year-review.git ~/.claude/skills/ai-year-review
```

**Codex**

```bash
git clone https://github.com/xuan666-lab/ai-year-review.git ~/.agents/skills/ai-year-review
```

会话解析用的是 [agentsview](https://github.com/kenn-io/agentsview)，不用另外安装：第一次运行时，`uvx` 会自动下载固定的 0.52.0 版（60–70 MB）。它不会改动你已经装好的 agentsview。

## 使用

对 agent 说“帮我做一份 AI 年度总结”。没有自动触发时，点名说“用 ai-year-review”。

```
1. 盘点     只看文件名、大小和时间，列出找到的工具，等你确认范围
2. 采集     把各家格式解析到一个本地库
3. 区分     分开你亲手发起的会话、自动任务和子 agent
4. 归类     模型逐个会话判断：什么活、做完没有、卡在哪
5. 洞察     脚本算数字，模型写结论
6. 出报告   校验通过后生成 HTML 和 PDF
```

第 4 步最花 token：每批最多 40 个会话，批数会先告诉你。归类结果有缓存，重跑时只处理新增和变过的会话。

## 支持的工具

| 情况 | 工具 |
|---|---|
| 用少量真实会话试过 | Claude Code、Claude Cowork、Codex、WorkBuddy、Kimi 命令行、Cursor（agent 记录）、OpenCode、OMP、Pi、Factory、Amp、QClaw、Antigravity CLI（只有概要） |
| agentsview 声称支持，本项目未验证 | Gemini CLI、Copilot、Windsurf、Trae（旧的明文数据）、Qoder、CodeBuddy、Qwen Code、iFlow、Kiro、Zed 等 |
| 导入官方导出包 | ChatGPT、Claude.ai（用合成数据测过），Gemini 网页版（未测） |
| 转成通用格式后导入 | 豆包、元宝、DeepSeek、扣子、Manus、Perplexity、LM Studio、LobeHub、Cherry Studio 等 |

每个工具的位置和验证程度见 [references/sources.md](references/sources.md)，通用格式见 [references/import-format.md](references/import-format.md)。

## 怎么保证报告可信

- **数字只来自脚本。** 结论里只能写 `{{指标名}}`，手写数字会报错，出不了报告。
- **每条结论都有证据。** 必须引用真实存在的会话，引用你的话必须逐字一致。
- **没读完不出报告。** 只要有一个会话没归类，就停在那一步。
- **样本少不算比例。** 不足 20 个会话的，不给百分比。
- **好玩的部分也是真数据。** 航程和徽章全由脚本计算，单独放一节，不影响前后的结论。token 含读入、缓存和输出，也含自动任务；没有 token 记录的工具不算。

工作类型、完成情况和返工原因由模型判断，没有逐条人工核对，报告附录里也会写明。

## 隐私

- 对各工具的会话数据只读，不改、不删、不移动。
- 归类时，脱敏后的会话摘要会发给你正在使用的模型。除此之外，skill 不上传会话内容，agentsview 的使用统计也已关闭。
- 脱敏靠规则匹配密钥、手机号、邮箱、身份证号和用户目录，**可能有遗漏，也认不出人名和公司名**。转发报告前请自己看一遍。
- `~/.ai-year-review/agentsview` 里有一份**未脱敏**的本地对话存档。不需要时删掉整个 `~/.ai-year-review` 即可，归类缓存也会一起删除。

## 已知限制

- 报告和说明目前只有中文。
- 只在 macOS 上测过，agentsview 要求 macOS 14 以上。它也有 Linux 和 Windows 安装包，但本 skill 没在上面跑过。
- 用少量真实会话和 15,000 个合成会话走通过全流程，还没有在完整的真实历史上跑过。
- 有些工具会自动清理旧会话，已经清掉的找不回来，年初的数据可能偏少。
- 不做费用统计。

## 开发

```bash
python3 -m unittest discover -s tests                                  # 单元测试，全部用合成数据
AI_YEAR_REVIEW_HOME=/tmp/demo python3 tests/make_demo.py /tmp/demo-out  # 生成 15,000 个会话的示例报告
```

```
ai-year-review/
├── SKILL.md        流程和规则
├── scripts/        collect.py 采集，analyze.py 统计，render.py 出报告（只用标准库）
├── references/     来源清单、归类说明、结论写法、导入格式
├── assets/         报告模板
├── tests/          单元测试和示例数据生成器
└── docs/           样例报告、截图和动图
```

## 许可证

MIT。会话解析由 [agentsview](https://github.com/kenn-io/agentsview)（MIT）完成，本仓库不包含它的代码。
