#!/usr/bin/env python3
"""合成约 15,000 个会话的示例数据，走一遍真实流程（prepare -> merge -> asks -> metrics -> render）。

  AI_YEAR_REVIEW_HOME=/tmp/demo python3 tests/make_demo.py <报告输出目录>
所有项目、对话和人都是编的。必须指定 AI_YEAR_REVIEW_HOME，免得覆盖真实数据。
"""
import json, os, random, subprocess, sys, time
from datetime import datetime
from pathlib import Path

if not os.environ.get("AI_YEAR_REVIEW_HOME") or len(sys.argv) != 2:
    sys.exit(__doc__)
SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
from common import WORK, load_json, save_json, set_tz, work_dir, write_jsonl

set_tz("Asia/Shanghai")
R = random.Random(20261224)
OWNERS, AUTOMATED, SUBAGENTS, EMPTY = 4600, 6900, 3000, 500

ramp = lambda *points: [points[0] + (points[-1] - points[0]) * i / 11 for i in range(12)] if len(points) == 2 else list(points)
PROJECTS = {  # 名称: (每月权重, 工作类型权重)
    "订单中台": (ramp(30, 4), {"写代码": 5, "排障": 4, "运维": 1}),
    "官网改版": ([4, 9, 16, 18, 10, 4, 2, 1, 1, 1, 1, 1], {"设计": 5, "写代码": 4, "写作": 1}),
    "知识库助手": ([0, 0, 1, 3, 7, 12, 18, 22, 25, 26, 27, 28], {"写代码": 5, "调研": 3, "排障": 3}),
    "经营看板": ([5, 5, 6, 6, 9, 12, 10, 8, 7, 6, 9, 14], {"数据分析": 7, "写代码": 2}),
    "客服小程序": ([0, 0, 0, 2, 6, 10, 12, 9, 6, 5, 4, 3], {"写代码": 5, "排障": 5, "设计": 1}),
    "周报与材料": (ramp(6, 9), {"写作": 5, "日常办公": 5}),
    "行业调研": ([3, 4, 4, 5, 5, 5, 6, 7, 9, 9, 8, 6], {"调研": 8, "写作": 2}),
    "服务器运维": (ramp(5, 4), {"运维": 7, "排障": 3}),
    "读书笔记": (ramp(2, 2), {"写作": 3, "其他": 2}),
    "家庭账本": ([2, 1, 1, 1, 0, 0, 0, 0, 0, 1, 1, 2], {"数据分析": 2, "写代码": 1}),
}
TOOLS = {  # 名称: (来源, 每月权重, 擅长)
    "Claude Code": ("claude", [18, 22, 26, 30, 32, 33, 34, 34, 33, 32, 32, 32], {"写代码": 1.6, "排障": 1.6, "运维": 1.3, "写作": .5, "日常办公": .3}),
    "Codex": ("codex", [4, 5, 7, 9, 13, 17, 22, 26, 29, 32, 34, 35], {"写代码": 1.7, "排障": 1.8, "调研": .6, "写作": .3, "日常办公": .2}),
    "Cursor": ("cursor", [40, 36, 30, 22, 15, 10, 6, 4, 3, 2, 2, 1], {"写代码": 1.8, "设计": 1.6, "调研": .3, "写作": .2}),
    "Kimi": ("kimi", [10, 10, 10, 9, 9, 8, 8, 7, 7, 7, 6, 6], {"调研": 2.6, "写作": 2, "日常办公": 1.4, "写代码": .2, "排障": .2}),
    "WorkBuddy": ("workbuddy", [0, 0, 0, 0, 0, 6, 9, 11, 12, 13, 13, 14], {"日常办公": 3, "数据分析": 2.4, "写作": 1.8, "写代码": .1, "排障": .1}),
    "ChatGPT": ("chatgpt", [14, 13, 12, 10, 9, 8, 7, 6, 6, 5, 5, 5], {"调研": 1.6, "写作": 1.6, "写代码": .4, "排障": .4}),
}
DONE = {"Claude Code": {"写代码": .74, "排障": .66, "设计": .5}, "Codex": {"写代码": .78, "排障": .8, "设计": .42},
        "Cursor": {"写代码": .6, "排障": .48, "设计": .68}, "Kimi": {"调研": .76, "写作": .7}, "WorkBuddy": {"日常办公": .84, "数据分析": .72, "写作": .62},
        "ChatGPT": {"调研": .64, "写作": .72}}
MONTH_VOLUME = [5, 4, 6, 7, 8, 9, 9, 10, 10, 11, 11, 10]
HOURS = [2, 1, .4, .2, .1, .1, .3, 1, 3, 8, 11, 10, 5, 6, 9, 10, 10, 8, 5, 5, 7, 9, 8, 5]
THINGS = "登录页 订单列表 退款流程 库存同步 权限校验 导出功能 搜索排序 消息推送 首页横幅 月度报表 用户标签 会话记录 价格计算 图片上传 定时任务 数据口径 接口文档 错误提示 缓存策略 批量导入 审批流 筛选条件 移动端布局 埋点上报".split()
WANT = {"写代码": "给{x}加上{y}", "排障": "{x}报错了，看一下是不是{y}引起的", "调研": "查一下同行的{x}怎么做，重点看{y}", "写作": "把{x}写成一页说明，讲清楚{y}",
        "数据分析": "算一下{x}这个月的变化，按{y}拆开", "运维": "把{x}部署到测试环境，顺便检查{y}", "设计": "{x}改得清爽一点，{y}放到第二屏", "日常办公": "整理{x}的会议纪要，把{y}单独列出来", "其他": "聊聊{x}和{y}的关系"}
DETAIL = ["背景是上周客户反馈操作步骤太多，希望少点几次就能走完", "只改这一处，别动其他页面，改完把影响范围列给我", "输入在共享目录里，输出放到同一个文件夹，文件名带上日期",
          "验收标准是老数据也能正常显示，空值不要报错", "先说你的判断和理由，我确认后再动手", "现有写法可以参考同目录下的另一个模块，风格保持一致", "如果发现原来的逻辑本身有问题，单独指出来，不要顺手改掉"]
PUSH = {"理解错需求": ["不是这个意思，我说的是{x}，不是{y}", "你理解错了，先别动{y}，只看{x}", "我没让你改{y}，是让你分析{x}"], "方案走偏": ["绕远了，{x}不需要重新设计，按原来的做法改就行", "别引入新的框架，{x}用现有的写法就够"],
        "结果有错": ["{x}还是报错，你跑一遍再告诉我好了", "数字不对，{x}和我手算的差很多", "{x}没有生效，刷新之后还是老样子"], "改动过头": ["{y}怎么也被改了？只改{x}，其他的还原", "太多了，{x}这一处改好就行，别顺手重构{y}"],
        "重复交代": ["前面说过了，{x}改完要自己跑一遍", "又忘了，{x}的回复先给结论"], "环境或工具故障": ["网络断了，{x}重新来一次", "依赖装不上，先跳过{y}"]}
ASKS = {"改完自己跑一遍再说完成": 46, "说好了之前先验证": 14, "先给结论再讲细节": 22, "回复先说结论": 12, "只改我说的地方": 24, "不要顺手改别的文件": 16,
        "动手前先说方案": 13, "用中文回复": 11, "文件名带日期": 6, "不要加没要求的功能": 9}
THEMES = [("改完要自己验证，再说完成", ["改完自己跑一遍再说完成", "说好了之前先验证"]), ("只改交代的地方", ["只改我说的地方", "不要顺手改别的文件", "不要加没要求的功能"]),
          ("先给结论，再讲细节", ["先给结论再讲细节", "回复先说结论"]), ("动手前先说方案", ["动手前先说方案"]), ("用中文回复", ["用中文回复"]), ("文件名带日期", ["文件名带日期"])]


def pick(weights):
    return R.choices(list(weights), list(weights.values()))[0]


def moment(month):
    day = R.randint(1, 24 if month == 12 else 28)
    d = datetime(2026, month, day, R.choices(range(24), HOURS)[0], R.randint(0, 59), R.randint(0, 59))
    return d.timestamp() if d.weekday() < 5 or R.random() < .4 else moment(month)


def session(i, tool, source, project, start, prompts, runs, **more):
    t, stamped, buckets = start, [], set()
    for text, run in zip(prompts, runs):
        stamped.append({"t": round(t), "n": len(text), "text": text})
        buckets |= {int((t + k) // 300) for k in range(0, int(run) + 1, 300)}
        t += run + R.randint(20, 500)
    return {"id": f"demo-{source}-{i:05d}", "sid": f"s-{i:08x}", "tool": tool, "source": source, "title": "", "project": project, "cwd": "", "errors": R.choice([0, 0, 0, 1, 3]),
            "summary_only": False, "tokens": round(sum(runs) * R.uniform(8, 25)) if source in ("claude", "codex", "workbuddy") else None, "used": round(sum(runs) * R.uniform(9e3, 4.2e4)) if source in ("claude", "codex", "workbuddy") else None, "model": "", "sig": {}, "start": round(start),
            "end": round(t), "timed": True, "prompts": stamped, "copied": False, "runs": [round(r) for r in runs], "active": round(sum(runs)), "tools": round(sum(runs) / 20),
            "buckets": sorted(buckets), "last": "已处理完，结果在上面。", **more}


def owner(i):
    month = R.choices(range(1, 13), MONTH_VOLUME)[0]
    project = pick({k: v[0][month - 1] for k, v in PROJECTS.items()})
    kind = pick(PROJECTS[project][1])
    tool = pick({k: v[1][month - 1] * v[2].get(kind, 1) for k, v in TOOLS.items()})
    x, y = R.sample(THINGS, 2)
    size = R.choices([0, 1, 2, 3], [22, 38, 28, 12])[0]
    first = WANT[kind].format(x=x, y=y)[:19 if size == 0 else None]
    if size:
        first += "。" + "。".join(R.sample(DETAIL, [0, 1, 4, 7][size]))
        first += "。补充材料：" + "，".join(f"{R.choice(THINGS)}第{R.randint(2, 40)}版" for _ in range(30)) if size == 3 else ""
    friction = []
    if R.random() < [.46, .34, .23, .19][size]:
        friction.append(pick({"结果有错": 30, "理解错需求": 24, "改动过头": 18, "方案走偏": 13, "重复交代": 15}))
    if R.random() < .09:
        friction.append("环境或工具故障")
    prompts, quote, asks = [first], "", []
    for f in friction:
        quote = R.choice(PUSH[f]).format(x=x, y=y)
        prompts.append(quote)
        if R.random() < .5:
            asks.append(pick(ASKS))
    prompts += R.sample(["继续", "可以，就这样", "再检查一遍边界情况", "提交吧", "顺便写个简短说明"], R.randint(0, 3))
    done = DONE[tool].get(kind, .6) - (.16 if friction else -.05)
    roll = R.random()
    outcome = "看不出" if roll < .12 else "完成" if roll < .12 + .88 * done else R.choice(["部分完成", "部分完成", "中途放弃"])
    long = R.random() < .05 + .015 * month
    runs = [min(R.lognormvariate(4.6 + (1.9 if long else 0) + .05 * month, .9), 14000) for _ in prompts]
    src = TOOLS[tool][0]
    label = {"goal": WANT[kind].format(x=x, y=y), "type": kind, "outcome": outcome, "friction": friction, "quote": quote,
             "artifact": f"{x}（{project}）" if outcome == "完成" else "", "asks": asks}
    return session(i, tool, src, project, moment(month), prompts, runs), label


def machine(i, kind):
    start = moment(R.choices(range(1, 13), ramp(3, 14))[0])
    tool, src = R.choice([("Codex", "codex"), ("Claude Code", "claude"), ("Claude Code", "claude"), ("OpenClaw", "openclaw")]) if kind != "sub" else R.choice([("Codex", "codex"), ("Claude Code", "claude")])
    if kind == "empty":
        return session(i, tool, src, "", start, [], [])
    sig = {"rel": "subagent"} if kind == "sub" else R.choice([{"entry": "sdk-cli"}, {"auto": 1}, {}, {"kind": "non-interactive"}])
    text = f"[cron:daily-{i % 7}] 汇总昨天的数据并生成日报" if sig == {} else "检查这批结果是否符合要求"
    return session(i, tool, src, R.choice(list(PROJECTS)), start, [text], [R.uniform(10, 400)], sig=sig)


def run_step(name, *args):
    began = time.time()
    r = subprocess.run([sys.executable, str(SCRIPTS / name), *args], text=True, capture_output=True, env={**os.environ, "TZ": "Asia/Shanghai"})
    if r.returncode:
        sys.exit(f"{name} {args}\n{r.stdout[-2000:]}\n{r.stderr[-3000:]}")
    print(f"{name} {' '.join(args[:1]):<9} {time.time() - began:5.1f} 秒")
    return r.stdout


def findings(truth, rows, themes):
    by_id = {s["sid"]: s for s in rows}

    def some(n, **want):
        """按条件找证据会话。"""
        out = []
        for sid, l in truth.items():
            s = by_id[sid]
            view = {**l, "tool": s["tool"], "project": s["project"], "month": datetime.fromtimestamp(s["start"]).month}
            if all((v in view[k]) if k == "friction" else view[k] == v for k, v in want.items()):
                out.append(sid)
        return out[:n]

    quote = lambda **want: next({"session": sid, "text": truth[sid]["quote"]} for sid in some(50, **want) if len(truth[sid]["quote"]) > 12)
    line = lambda m, project, text: {"month": f"2026-{m:02d}", "text": text, "evidence": some(2, project=project, month=m, outcome="完成")}
    return {
        "headline": "这一年把重心从订单系统搬到了知识库，最费劲的是反复说同样的话",
        "numbers": [{"metric": "sessions.owner", "label": "次亲手发起的会话"}, {"metric": "hours", "label": "和 AI 一起干活"}, {"metric": "days.active", "label": "天用过 AI"},
                    {"metric": "done", "label": "能看出结果的会话做完了"}, {"metric": "rework", "label": "的会话返过工"}],
        "top3_title": "活换了，工具换了，毛病没换",
        "top3": [
            {"title": "“改完要自己验证”交代了 {{theme.1.count}} 个会话", "body": ["这句话在 {{theme.1.months}} 个月里都出现过，换工具也没有消失。它从来没有写进任何长期生效的规则。"],
             "so_what": "所以呢：把它写进全局规则，比每次提醒省事，最后一节的第一条可以直接复制。", "evidence": ["theme:1"]},
            {"title": "排障交给 Codex，做完的比例是 {{tool.Codex.type.排障.done}}", "body": ["同样是排障，Claude Code 是 {{tool.Claude Code.type.排障.done}}，Cursor 是 {{tool.Cursor.type.排障.done}}。设计类正好反过来，Cursor 更稳。"],
             "so_what": "所以呢：先看是哪类活再选工具，不要看手边开着哪个。", "evidence": some(3, tool="Codex", type="排障", outcome="完成")},
            {"title": "需求写得越短，返工越多", "body": ["首条需求在二十字以内时，返工率是 {{length.20 字以内.rework}}；写到四百字以上，降到 {{length.400 字以上.rework}}。"],
             "so_what": "所以呢：开口前多写一句“怎样算做完”，比事后纠正便宜。", "evidence": some(3, friction="理解错需求")}],
        "focus": {"title": "订单中台慢慢收尾，知识库助手接过了大头", "body": ["开头几个月，{{project.订单中台.share_early}} 的会话都在订单中台上；到最后几个月只剩 {{project.订单中台.share_late}}。知识库助手同期升到 {{project.知识库助手.share_late}}。", "官网改版集中在 3 月到 5 月，之后基本没再碰。"],
                  "evidence": some(2, project="订单中台", month=1) + some(1, project="知识库助手", month=11)},
        "tools": {"title": "排障给 Codex，办公和数据给 WorkBuddy", "body": ["Cursor 从开头的 {{tool.Cursor.share_early}} 掉到最后的 {{tool.Cursor.share_late}}，空出来的份额主要去了 Codex。", "WorkBuddy 6 月才开始用，日常办公的完成率是 {{tool.WorkBuddy.type.日常办公.done}}，这类活不必再交给写代码的工具。"],
                  "evidence": some(3, tool="WorkBuddy", type="日常办公", outcome="完成")},
        "collab": {"title": "放手让它跑的时间变长了，开口还是太短", "body": ["最长的那一成交代，1 月至少能连续跑 {{run.p90.first}}，12 月是 {{run.p90.last}}。有 {{parallel.share}} 的干活时间同时开着不止一个会话。", "发消息最多的是 {{hour.peak}}，深夜占 {{share.night}}。"],
                   "evidence": some(3, project="知识库助手", month=12)},
        "friction": {"title": "返工多半是结果没验证，或者没听懂要什么", "body": ["最常见的是结果有错，出现在 {{friction.结果有错.count}} 个会话里。环境故障不算返工，排在后面的是理解错需求，{{friction.理解错需求.count}} 个。", "下面这几条要求换着说法讲了一整年。"],
                     "evidence": some(3, friction="结果有错"), "quotes": [quote(friction="结果有错"), quote(friction="改动过头"), quote(friction="理解错需求")]},
        "results": {"title": "交付最密的是下半年，搁下的多是没人催的事", "body": ["全年有 {{outcome.完成.count}} 个会话做完，{{outcome.中途放弃.count}} 个中途放下。"], "evidence": some(3, outcome="完成", project="经营看板"),
                    "timeline": [line(1, "订单中台", "订单中台补齐退款和库存同步"), line(3, "官网改版", "官网新版首页定稿"), line(4, "官网改版", "官网改版上线，移动端布局跟进"), line(6, "客服小程序", "客服小程序第一版能用"),
                                 line(8, "知识库助手", "知识库助手接入搜索和权限"), line(10, "行业调研", "完成同行调研，形成一页说明"), line(12, "经营看板", "经营看板换成新的数据口径")],
                    "dropped": [{"text": "家庭账本断断续续开了几次头，没有做完", "evidence": some(2, project="家庭账本", outcome="中途放弃") or some(1, project="家庭账本")}, {"text": "读书笔记的整理方案没有定下来", "evidence": some(2, project="读书笔记", outcome="中途放弃")}]},
        "changes": {"title": "把说过很多遍的话写下来，让工具自己记住", "body": [], "items": [
            {"title": "把“先验证再说完成”写进全局规则", "kind": "规则", "why": "这条交代过 {{theme.1.count}} 个会话，是重复最多的要求。", "evidence": ["theme:1"], "text": "完成任何改动后，先自己运行或打开检查一遍，再告诉我做完了。\n回复里写明检查了什么、结果如何；没检查的部分直接说没检查。"},
            {"title": "限定改动范围", "kind": "规则", "why": "“只改交代的地方”说过 {{theme.2.count}} 个会话，改动过头又带来 {{friction.改动过头.count}} 次返工。", "evidence": ["theme:2"], "text": "只改我点名的地方。发现别处有问题，列出来给我看，不要顺手改。"},
            {"title": "做一个开工清单 skill", "kind": "skill", "why": "短需求的返工率是 {{length.20 字以内.rework}}，长需求明显更低。", "evidence": some(3, friction="理解错需求"), "text": "名称：开工清单\n触发：我的需求不足两句话，而且要改代码或出文件时\n做法：先用三行复述目标、范围、怎样算做完，我点头后再动手"},
            {"title": "周报改成定时生成", "kind": "自动化", "why": "周报与材料占了 {{project.周报与材料.sessions}} 个会话，步骤几乎一样。", "evidence": some(3, project="周报与材料", type="日常办公"), "text": "每周五 17:00，读取本周各项目的提交记录和会议纪要，\n按“做完的、卡住的、下周要做的”三段写成草稿，放进周报目录，等我修改后再发。"}]},
    }


def main():
    work_dir()
    run = WORK / "run-20260101-20261224"
    run.mkdir(exist_ok=True)
    made = [owner(i) for i in range(OWNERS)]
    truth = {s["sid"]: l for s, l in made}
    rows = [s for s, _ in made]
    for kind, n in (("auto", AUTOMATED), ("sub", SUBAGENTS), ("empty", EMPTY)):
        rows += [machine(len(rows) + k, kind) for k in range(n)]
    rows.sort(key=lambda s: s["start"])
    write_jsonl(run / "sessions.jsonl", rows)
    save_json(run / "demo.json", True)
    save_json(run / "sources.json", {"sources": [], "manual": [{"tool": "豆包 / 豆包工作", "hint": "没有公开的本地会话格式，请导出或复制对话，转成通用导入格式"}, {"tool": "元宝", "hint": "未确认本地会话格式，请导出或复制后导入"}]})
    save_json(WORK / "current.json", {"run": run.name, "since": "2026-01-01", "until": "2026-12-24", "tz": "Asia/Shanghai", "collected": "示例"})
    (WORK / "labels.jsonl").unlink(missing_ok=True)
    print(f"合成 {len(rows)} 个会话")
    print(run_step("analyze.py", "prepare"))
    for path in (run / "batches").glob("b*.md"):
        ids = [l[4:] for l in path.read_text("utf-8").splitlines() if l.startswith("### ")]
        save_json(path.with_suffix(".json"), [{"id": i, **truth[i]} for i in ids])
    print(run_step("analyze.py", "merge"))
    run_step("analyze.py", "asks")
    ids = {a["text"]: a["id"] for a in load_json(run / "asks.json")}
    save_json(run / "themes.json", [{"name": n, "members": [ids[m] for m in ms if m in ids]} for n, ms in THEMES])
    (run / "metrics.txt").write_text(run_step("analyze.py", "metrics"), "utf-8")
    save_json(run / "findings.json", findings(truth, rows, THEMES))
    print(run_step("render.py", "--out", sys.argv[1]))


if __name__ == "__main__":
    main()
