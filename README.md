# ai-year-review

> 中文: [README.zh.md](README.zh.md)

A skill for **Claude Code** and **Codex** that gathers the chat history of every AI tool on your machine into one evidence-backed year-in-review report, as a single-file HTML page and a PDF.

> The report and the skill instructions are currently in **Chinese only**.

It does not stop at token counts. It answers:

- Where your effort went this year, and how the focus shifted
- Which tool actually finishes which kind of work
- Where you keep redoing things, and which instructions you keep repeating
- What to change next, as rules, skills and automations you can paste

![Report opening: headline, key numbers and three findings](docs/overview.png)

![Completion rate by tool and type of work, and monthly share per tool](docs/tools.png)

The screenshots use synthetic data. Full sample: [PDF](docs/sample-report.pdf), [HTML](docs/sample-report.html) (download it and open it in a browser).

## Install

Requires Python 3.10+ and [uv](https://docs.astral.sh/uv/). Automatic PDF export needs Chrome or Edge; without them, open the HTML in a browser and print it.

**Claude Code**

```bash
git clone https://github.com/xuan666-lab/ai-year-review.git ~/.claude/skills/ai-year-review
```

**Codex**

```bash
git clone https://github.com/xuan666-lab/ai-year-review.git ~/.agents/skills/ai-year-review
```

Sessions are parsed by [agentsview](https://github.com/kenn-io/agentsview). You do not need to install it: on first run, `uvx` downloads the pinned version 0.52.0 (60–70 MB). An agentsview you already have is left alone.

## Use

Ask your agent for an "AI 年度总结" (AI year review). If it does not trigger, name it: "use ai-year-review".

```
1. Inventory   file names, sizes and dates only; lists the tools found and waits for your OK
2. Collect     parses every tool's format into one local database
3. Separate    your own sessions vs. automated runs vs. subagents
4. Classify    the model labels each session: type of work, outcome, friction
5. Insights    scripts compute the numbers, the model writes the conclusions
6. Report      validates, then writes HTML and PDF
```

Step 4 uses the most tokens: up to 40 sessions per batch, and you are told the batch count first. Labels are cached, so a rerun only handles new or changed sessions.

## Supported tools

| Status | Tools |
|---|---|
| Tried on a few real sessions | Claude Code, Claude Cowork, Codex, WorkBuddy, Kimi CLI, Cursor (agent transcripts), OpenCode, OMP, Pi, Factory, Amp, QClaw, Antigravity CLI (summaries only) |
| Claimed by agentsview, not verified here | Gemini CLI, Copilot, Windsurf, Trae (older unencrypted data), Qoder, CodeBuddy, Qwen Code, iFlow, Kiro, Zed and others |
| Import the official export | ChatGPT, Claude.ai (tested with synthetic data), Gemini web (untested) |
| Convert to the generic import format | Doubao, Yuanbao, DeepSeek, Coze, Manus, Perplexity, LM Studio, LobeHub, Cherry Studio and others |

Paths and verification level per tool: [references/sources.md](references/sources.md). Generic format: [references/import-format.md](references/import-format.md).

## Why you can trust the numbers

- **Numbers come from scripts only.** Conclusions may only use `{{metric}}` placeholders. A handwritten number fails the build.
- **Every conclusion cites evidence.** Cited sessions must exist, and quotes must match your words exactly.
- **No partial reports.** One unclassified session is enough to stop the run.
- **No percentages from small samples.** Below 20 sessions, no ratio is produced.

Type of work, outcome and causes of rework are judged by the model and not checked by hand. The report's appendix says so too.

## Privacy

- Your tools' session data is read-only: never edited, deleted or moved.
- During classification, redacted session excerpts go to the model you are already using. Apart from that, the skill uploads no session content, and agentsview's telemetry is turned off.
- Redaction matches patterns for keys, phone numbers, emails, Chinese ID numbers and home directories. **It can miss things, and it does not recognise personal or company names.** Read the report before you share it.
- `~/.ai-year-review/agentsview` holds an **unredacted** local archive of your conversations. Delete `~/.ai-year-review` when you no longer need it; this also removes the label cache.

## Known limits

- Tested on macOS only; agentsview needs macOS 14+. It also ships Linux and Windows builds, but this skill has not been run there.
- The full flow has been run on a small set of real sessions and on 15,000 synthetic ones, not yet on a complete real history.
- Some tools delete old sessions on their own. Those cannot be recovered, so the early months may look thin.
- No cost statistics.

## Development

```bash
python3 -m unittest discover -s tests                                  # unit tests, synthetic data only
AI_YEAR_REVIEW_HOME=/tmp/demo python3 tests/make_demo.py /tmp/demo-out  # sample report from 15,000 synthetic sessions
```

```
ai-year-review/
├── SKILL.md        workflow and rules
├── scripts/        collect.py, analyze.py, render.py (standard library only)
├── references/     source list, labelling guide, how to write findings, import format
├── assets/         report template
├── tests/          unit tests and sample data generator
└── docs/           sample report and screenshots
```

## License

MIT. Session parsing is done by [agentsview](https://github.com/kenn-io/agentsview) (MIT); none of its code is included here.
