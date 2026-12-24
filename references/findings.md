# findings.json 写法

先读完 `metrics` 命令打印的全部指标，再用 `labels.jsonl`、`asks.json`、`metrics.json` 找证据会话，最后动笔。

## 三条硬规则（渲染脚本会检查，不合格就报错）

1. **不手写数字。** 用 `{{指标名}}`，脚本代入带单位的文字，例如 `{{hours}}` 变成“1,618 小时”。日期（2026 年、3 月）、名称（GPT-5）、反引号里的内容可以直接写。“三成”“两倍”也算数字。
2. **每条都要有证据。** `evidence` 里写会话编号 `s-xxxxxxxx`，或 `theme:编号`（取该主题下的全部会话）。编号必须是本人发起的会话。
3. **引用必须是原话。** `quotes` 里的 `text` 要能在那个会话的用户消息里逐字找到。

指标不存在，多半是样本不足 20 个，这时换个说法或不写，不要绕过去。

## 怎样算一条好结论

- 标题就是结论，读标题就知道发生了什么。“使用概览”“工具分布”不是结论。
- 对比要写出两边。“Codex 排障完成率高”要说清比谁高。
- 相关不等于因果，写“返工更多”，不写“导致返工”。
- 某个工具早期会话可能已被它自己清理（见附录覆盖情况），不要据此说“上半年没用”。
- 不写性格标签、打分、鸡汤和夸奖。写“你”或省略主语都行，全文统一；不写“用户”，报告可能会转发给别人。
- 不写人名、公司名、账号。项目名敏感时，在 `settings.json` 的 `project_alias` 里换个叫法。

## 结构

```json
{
  "headline": "一句话总评，说出这一年最大的变化和最大的问题",
  "numbers": [{"metric": "sessions.owner", "label": "次亲手发起的会话"}],
  "top3_title": "把三个发现概括成一句",
  "top3": [{"title": "", "body": ["至少引用一个指标"], "so_what": "所以呢：……", "evidence": ["s-1a2b3c4d"]}],
  "focus":    {"title": "", "body": [""], "evidence": []},
  "tools":    {"title": "", "body": [""], "evidence": []},
  "collab":   {"title": "", "body": [""], "evidence": []},
  "friction": {"title": "", "body": [""], "evidence": [], "quotes": [{"session": "s-1a2b3c4d", "text": "原话"}]},
  "results":  {"title": "", "body": [""], "evidence": [],
               "timeline": [{"month": "2026-03", "text": "官网新版上线", "evidence": []}],
               "dropped":  [{"text": "", "evidence": []}]},
  "changes":  {"title": "", "body": [], "items": [
               {"title": "", "kind": "规则", "why": "", "evidence": ["theme:1"], "text": "可以直接复制的完整文字"}]}
}
```

- `numbers` 1 到 5 个；`top3` 正好 3 条；`changes.items` 3 到 5 条。
- `focus` 回答重心怎么迁移；`tools` 回答哪类活该交给谁；`collab` 讲作息、放手程度、并行、需求长短；`friction` 重点讲反复交代的要求，引用 2 到 4 句原话。
- `timeline` 一个月最多一行，没有成果的月份跳过。
- `kind` 只能是 规则、skill、自动化。`text` 要完整到能直接粘贴使用，可以写数字；规则写清适用范围，skill 写清名称、触发、做法，自动化写清时间、输入、产出。
- 图表由脚本自动放进对应章节，不用在这里写。

## 主题合并（themes.json，在写 findings 之前）

读完 `asks.txt` 全部内容，把意思相同的要求合成一个主题：

```json
[{"name": "改完要自己验证，再说完成", "members": ["a1", "a7", "a23"]}]
```

一个编号只能归到一个主题；只出现一次、没有同类的不用收。主题编号按写入顺序从 1 开始，即 `theme:1`。
