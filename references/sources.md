# 来源支持情况

解析由固定版本的 agentsview 0.52.0 完成。三档分开看：**样本验证过**是拿本机每个工具 1 到 5 个真实会话试过，多数和原文件的消息数对过，例外写在表里；**上游声称支持**只是文档这么写，没有核对；**不能自动读取**要先导出。核对日期 2026-12-24。

`collect.py inventory` 会按这张表检查当前机器，以它的输出为准。

## 一、本机样本验证过

| 工具 | 位置 | 核对到什么 |
|---|---|---|
| Claude Code | `~/.claude/projects/` | 轮次、无界面调用。子 agent 只用合成数据测过。钩子注入的内容会被排除。旧会话会被工具自己清理 |
| Claude Cowork | `~/Library/Application Support/Claude/local-agent-mode-sessions/` | 轮次、标题 |
| Codex | `~/.codex/sessions/`、`~/.codex/archived_sessions/` | 轮次。压缩成 `.jsonl.zst` 的旧会话也能读 |
| WorkBuddy | `~/.workbuddy/projects/` | 轮次、工具调用数、标题、子 agent，真实需求从 `<user_query>` 里取 |
| Kimi（命令行） | `~/.kimi/sessions/` | 轮次。项目名只有哈希，按无项目处理 |
| Cursor（agent 记录） | `~/.cursor/projects/` | 能读出对话，只看了解析结果，没有和原文件逐条计数。没有逐条时间 |
| OpenCode | `~/.local/share/opencode/` | 能读出对话和时间，只看了解析结果，没有逐条计数 |
| OMP、Pi | `~/.omp/agent/sessions/`、`~/.pi/agent/sessions/` | 轮次 |
| Factory、Amp、QClaw | `~/.factory/sessions/`、`~/.local/share/amp/threads/`、`~/.qclaw/agents/` | 轮次；Amp 只看了解析结果。新版 Amp 可能只在本地留空壳 |
| Antigravity CLI | `~/.gemini/antigravity-cli/` | 只看了解析结果。只有概要：能看到用户的话，看不到完整回复。加密的 `.pb` 读不了 |

Grok（`~/.grok/sessions/`）只抽到一个没有对话的会话，空会话识别正确，正常会话未核对。

## 二、上游声称支持，本机未验证

| 工具 | 位置 |
|---|---|
| WorkBuddy AI 版 | `~/.workbuddy-ai/projects/`。上游默认不扫，本 skill 已加进配置；只用合成文件测过 |
| CodeBuddy | `~/.codebuddy/projects/`；旧版 IDE 在 `CodeBuddyExtension/Data/` |
| Kimi Work | `~/Library/Application Support/kimi-desktop/daimon-share/daimon/runtime/kimi-code/home/sessions/` |
| Qoder / QoderWork | `~/.qoder/projects/`、`~/.qoderwork/projects/`、`~/.qoder-cn/projects/`、`~/Library/Application Support/Qoder/SharedClientCache/cli/projects/` |
| Trae | `~/Library/Application Support/Trae/User/`。只支持旧的明文数据，新版加密数据不支持。命令行版在 `~/.trae/cli/sessions/` |
| 通义系 | Qwen Code `~/.qwen/projects/`；QwenPaw `~/.copaw/workspaces/`、`~/.qwenpaw/workspaces/` |
| iFlow、ZCode、MiMoCode、StepCode | `~/.iflow/projects/`、`~/.zcode/cli/`、`~/.local/share/mimocode/`、`~/.stepcode/agent/sessions/` |
| Gemini CLI、Antigravity IDE | `~/.gemini/`、`~/.gemini/antigravity/` |
| Copilot | 命令行 `~/.copilot/`；VS Code `~/Library/Application Support/Code/User/` |
| Windsurf | `~/Library/Application Support/Windsurf/User/` |
| Cursor（IDE 数据库） | `~/Library/Application Support/Cursor/User/globalStorage/` |
| Cline CLI、Kiro、Goose 新版、OpenClaw、Hermes、Zed、Warp 等 | 见 `uvx agentsview@0.52.0 source list` |

在 Windows、Linux 上位置不同，同样以 `source list` 为准。本 skill 只在 macOS 上测过。

## 三、不能自动读取，需要导入

| 工具 | 怎么拿到数据 | 依据 |
|---|---|---|
| ChatGPT | 设置 → Data controls → Export data，邮件里的链接 24 小时有效。商业版工作区没有这个入口。拿到 ZIP 后 `collect.py import --type chatgpt` | [官方说明](https://help.openai.com/en/articles/7260999-how-do-i-export-my-chatgpt-history-and-data) |
| Claude.ai | 网页或桌面版 设置 → Privacy → Export data。`collect.py import --type claude-ai` | [官方说明](https://support.claude.com/en/articles/9450526-how-can-i-export-my-claude-data) |
| Gemini 网页 / App | `collect.py import --type gemini-apps`，导出步骤未确认 | agentsview 文档 |
| 豆包、豆包工作 | 没找到官方说明的本地会话格式，也没找到官方的整体导出说明。把要纳入的对话导出或复制出来，转成[通用导入格式](import-format.md) | 未确认 |
| LobeHub | 话题菜单 → Export，选 JSON 或文本 | [官方文档](https://lobehub.com/docs/usage/agent/topic) |
| Cherry Studio | 支持把对话导出成 Markdown | [官方文档](https://cherryai.com.cn/docs) |
| LM Studio、旧版 Goose | 本地文件格式简单，按[通用导入格式](import-format.md)里的说明转换 | 本机样本转换并核对过 |
| 元宝、千问网页版、Kimi 网页版、DeepSeek 网页版、扣子、MiniMax、Manus、Perplexity | 未确认有官方整体导出，先看产品设置里有没有；没有就复制要紧的对话，转成通用导入格式 | 未确认 |

第三方浏览器插件能批量导出其中一些，但它们会读取已登录账号的全部对话。是否安装由用户决定，不要主动装。
