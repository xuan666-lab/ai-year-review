#!/usr/bin/env python3
"""把 metrics.json 和 findings.json 渲染成单文件 HTML，并转 PDF。

  render.py [--out 目录] [--no-pdf]
"""
import argparse, html, os, re, shutil, subprocess, tempfile
from datetime import datetime
from pathlib import Path

from analyze import KINDS, MIN_N, complete_labels, load_sessions, squash
from common import die, load_json, local, redact

TOPICS = {"focus": "精力去了哪里", "tools": "不同工具各干什么", "collab": "怎么和 AI 协作",
          "friction": "哪里在反复返工", "results": "做成了什么，搁下了什么", "changes": "接下来可以改的事"}
KIND_OF_CHANGE = ("规则", "skill", "自动化")
esc = lambda t: html.escape(str(t), quote=True)


class Problems(list):
    """攒齐所有问题一次报完，免得改一个跑一次。"""


# ---------- 校验与代入 ----------
_HOLDER = re.compile(r"\{\{\s*(.+?)\s*\}\}")
_ALLOWED = re.compile(r"`[^`]*`|(?:19|20)\d\d ?年|\d{1,2} ?月(?: ?\d{1,2} ?日)?|[A-Za-z][A-Za-z0-9_.+-]*|\d[A-Za-z0-9_.+-]*[A-Za-z][A-Za-z0-9_.+-]*")
_CN_NUMBER = re.compile(r"(?<!第)[二两三四五六七八九十百千万]+(?:多|来|几)?(?:成|倍|次|个会话|个小时|个月|天|分钟|小时|分之)|百分之|一半|过半")


def handwritten_number(text):
    """找出没有用占位符的数字；日期、代码片段和 GPT-5 这类名字放行。"""
    rest = _ALLOWED.sub(" ", _HOLDER.sub(" ", text))
    hit = re.search(r"\d[\d,.]*%?", rest) or _CN_NUMBER.search(rest)
    return hit and hit[0]


class Report:
    def __init__(self, data, findings, owners, labels):
        self.values, self.charts, self.meta = data["values"], data["charts"], data["meta"]
        self.f, self.labels = findings, labels
        self.sessions = {s["sid"]: s for s in owners}
        self.themes = {f"theme:{t['id']}": t["sids"] for t in self.charts["themes"]}
        self.problems, self.cited = Problems(), {}

    def text(self, raw, where):
        if not isinstance(raw, str) or not raw.strip():
            self.problems.append(f"{where}: 缺少文字")
            return ""
        number = handwritten_number(raw)
        if number:
            self.problems.append(f"{where}: 手写了数字“{number}”，请改用 {{{{指标名}}}}")

        def fill(m):
            v = self.values.get(html.unescape(m[1]))
            if v is None:
                self.problems.append(f"{where}: 不存在的指标 {html.unescape(m[1])}（样本不足 {MIN_N} 个的比例也不会生成）")
                return "?"
            return esc(v["text"])
        return re.sub(r"`([^`]*)`", r"\1", _HOLDER.sub(fill, esc(redact(raw))))

    def paragraphs(self, items, where):
        items = [items] if isinstance(items, str) else items or []
        return "".join(f"<p>{self.text(p, where)}</p>" for p in items)

    def evidence(self, refs, where):
        sids = []
        for ref in refs or []:
            found = self.themes.get(ref) or ([ref] if ref in self.sessions else None)
            if not found:
                self.problems.append(f"{where}: 证据 {ref} 不是本人发起的会话，也不是主题编号")
            sids += found or []
        if not sids:
            self.problems.append(f"{where}: 没有证据，不能进报告")
            return ""
        sids = list(dict.fromkeys(sids))
        shown = sids[:3]
        self.cited.update(dict.fromkeys(shown))
        links = "；".join(f'<a href="#{s}">{esc(self.brief(s))}</a>' for s in shown)
        more = f" 等 {len(sids)} 个会话" if len(sids) > len(shown) else ""
        return f'<p class="src">依据：{links}{more}</p>'

    def brief(self, sid):
        s = self.sessions[sid]
        goal = self.labels[sid]["goal"]
        day = local(s["start"])
        year = f"{day.year}年" if len(self.charts["months"]) > 12 else ""
        return f"{year}{day.month}月{day.day}日 {s['tool']}，{goal[:24]}{'…' if len(goal) > 24 else ''}"

    def quote(self, q, where):
        s = self.sessions.get(q.get("session"))
        if not s:
            self.problems.append(f"{where}: 引用的会话 {q.get('session')} 不存在")
            return ""
        if not squash(q["text"]) or squash(q["text"]) not in squash("".join(p["text"] for p in s["prompts"])):
            self.problems.append(f"{where}: 这句话在会话 {q['session']} 里找不到原文：{q['text'][:30]}")
        self.cited[q["session"]] = None
        return f'<blockquote><p>{esc(redact(q["text"])[:160])}</p><footer><a href="#{q["session"]}">{esc(self.brief(q["session"]))}</a></footer></blockquote>'

    def ticks(self, unit=""):
        """十二个月以内逐月标；更长的范围只标每年第一个月，避免挤在一起又分不清年份。"""
        months = self.charts["months"]
        return "".join(f"<span>{f'{int(m[5:])}{unit}' if len(months) <= 12 else f'{m[2:4]}年' if not i or m.endswith('-01') else ''}</span>" for i, m in enumerate(months))

    # ---------- 图表：全部是 HTML/CSS，数字直接写在图上 ----------
    def month_rows(self, rows, caption, note, share=False):
        months = self.charts["months"]
        if share:
            sums = [sum(r["months"][i] for r in rows) for i in range(len(months))]
            grid = [[v / t if t else 0 for v, t in zip(r["months"], sums)] for r in rows]
        else:
            grid = [r["months"] for r in rows]
        top = max((v for g in grid for v in g), default=0) or 1
        show = (lambda v: f"{v * 100:.0f}%") if share else (lambda v: f"{v:,}")
        out = []
        for r, g in zip(rows, grid):
            peak = g.index(max(g))
            bars = "".join(f'<span{" class=max" if i == peak and v else ""} title="{months[i]}：{show(v)}">{show(v) if i == peak and v else ""}'
                           f'<i style="height:{v / top * 30:.1f}px"></i></span>' for i, v in enumerate(g))
            out.append(f'<div class="name">{esc(r["name"])}</div><div><div class="bars">{bars}</div></div><div class="tot">{r["total"]:,}</div>')
        out.append(f'<div class="axis">月份</div><div class="axis"><div class="bars tick">{self.ticks()}</div></div><div class="axis tot">合计</div>')
        return figure(caption, note, f'<div class="rows">{"".join(out)}</div>')

    def matrix(self):
        mx = self.charts["matrix"]
        rates = [c["done"] for r in mx["rows"] for c in r["cells"][:5] if c["done"] is not None]
        if not rates:
            return ""
        low, high = min(rates), max(rates)
        body = ""
        for r in mx["rows"]:
            tds = ""
            for c in r["cells"][:5]:
                if c["done"] is None:
                    tds += f'<td class="few">{c["n"] or "–"}</td>'
                else:
                    a = .04 + .5 * ((c["done"] - low) / (high - low) if high > low else .5)
                    tds += f'<td style="background:rgba(var(--rgb),{a:.2f})">{c["done"] * 100:.0f}%<small>{c["n"]} 个</small></td>'
            body += f'<tr><th scope="row">{r["type"]}</th>{tds}</tr>'
        head = "".join(f'<th scope="col">{esc(t)}</th>' for t in mx["tools"][:5])
        return figure("每类活交给每个工具的完成率", ("只列会话最多的 5 个工具。" if len(self.charts["tools"]) > 5 else "") + f"颜色越深完成率越高。小字是会话数；能看出结果的不足 {MIN_N} 个时只写会话数，不算比例。",
                      f'<table class="mx"><thead><tr><th></th>{head}</tr></thead><tbody>{body}</tbody></table>')

    def heat(self):
        grid = self.charts["heat"]
        top = max(map(max, grid)) or 1
        cells = ""
        for name, row in zip("一二三四五六日", grid):
            cells += f"<span>周{name}</span>" + "".join(
                f'<i style="background:rgba(var(--rgb),{.05 + .95 * v / top:.2f})" title="周{name} {h} 点：{v} 条"></i>' for h, v in enumerate(row))
        cells += "<span></span>" + "".join(f'<span class="h">{h if h % 6 == 0 else ""}</span>' for h in range(24))
        return figure("一周里什么时候在和 AI 说话", f"每格是一个钟点，颜色越深消息越多，最深的一格 {top:,} 条。横轴是 0 到 23 点。", f'<div class="heat">{cells}</div>')

    def runs(self):
        vals, months = self.charts["runs"], self.charts["months"]
        if sum(v is not None for v in vals) < 2:
            return ""
        top = max(v for v in vals if v is not None) or 1
        bars = "".join(f'<span{" class=max" if v == top else ""}>{"" if v is None or (len(months) > 12 and v != top) else f"{v:.0f}"}<i style="height:{(v or 0) / top * 82:.0f}%"></i></span>' for v in vals)
        return figure("跑得最久的那一成交代，至少能让 AI 连续干多少分钟", f"按月统计。消息间隔超过 10 分钟只算 10 分钟；某月不足 {MIN_N} 次交代就空着。",
                      f'<div class="bars tall">{bars}</div><div class="bars tick">{self.ticks("月")}</div>')

    def length(self):
        rows = self.charts["length"]
        if any(r["rework"] is None for r in rows):
            return ""
        top = max(r["rework"] for r in rows) or 1
        return figure("第一句需求写多长，和后来返不返工", "返工指出现理解错、走偏、结果有错、改过头或重复交代。只说明两者一起出现，不证明因果。",
                      hbars([(r["name"], r["rework"] / top, f"{r['rework'] * 100:.0f}% 返工，{r['n']:,} 个会话") for r in rows]))

    def friction(self):
        rows = [r for r in self.charts["friction"] if r["n"]]
        if not rows:
            return ""
        top, enough = rows[0]["n"], len(self.sessions) >= MIN_N
        return figure("哪种摩擦最常见", "一个会话可以同时有几种摩擦。", hbars([(r["name"], r["n"] / top, f"{r['n']:,} 个" + (f"，{r['share'] * 100:.0f}%" if enough else "")) for r in rows]))

    def theme_table(self):
        rows = self.charts["themes"][:8]
        if not rows:
            return ""
        body = "".join(f'<tr><td>{esc(r["name"])}</td><td class="n">{r["count"]}</td><td class="n">{r["months"]}</td><td class="n">{r["tools"]}</td></tr>' for r in rows)
        return figure("同一件事，交代过多少遍", "把意思相同的要求合并后，数它出现在多少个会话里。",
                      f'<table><thead><tr><th>反复交代的要求</th><th class="n">会话数</th><th class="n">跨几个月</th><th class="n">跨几个工具</th></tr></thead><tbody>{body}</tbody></table>')

    # ---------- 章节 ----------
    def section(self, key, charts=""):
        sec = self.f.get(key)
        if not isinstance(sec, dict):
            self.problems.append(f"{key}: 缺少这一节")
            return ""
        head = f'<section id="{key}"><p class="topic">{TOPICS[key]}</p><h2>{self.text(sec.get("title"), key + ".title")}</h2>'
        body = self.paragraphs(sec.get("body"), key + ".body")
        source = "" if key == "changes" else self.evidence(sec.get("evidence"), key)
        extra = getattr(self, "extra_" + key, lambda s: "")(sec)
        return f"{head}{body}{source}{charts}{extra}</section>"

    def extra_friction(self, sec):
        return "".join(self.quote(q, "friction.quotes") for q in sec.get("quotes") or [])

    def extra_results(self, sec):
        out = ""
        for i, r in enumerate(sec.get("timeline") or []):
            month = str(r.get("month"))
            if month not in self.charts["months"]:
                self.problems.append(f"results.timeline: 月份 {month} 不在范围内")
                continue
            out += f'<div class="line"><b>{f"{int(month[5:])} 月" if len(self.charts["months"]) <= 12 else month[2:].replace("-", ".")}</b><div>{self.text(r.get("text"), f"results.timeline[{i}]")}{self.evidence(r.get("evidence"), f"results.timeline[{i}]")}</div></div>'
        dropped = "".join(f'<div class="line"><b>搁下</b><div>{self.text(r.get("text"), f"results.dropped[{i}]")}{self.evidence(r.get("evidence"), f"results.dropped[{i}]")}</div></div>'
                          for i, r in enumerate(sec.get("dropped") or []))
        return out + (f'<h3 class="gap">中途放下的事</h3>{dropped}' if dropped else "")

    def extra_changes(self, sec):
        items = sec.get("items") or []
        if not 3 <= len(items) <= 5:
            self.problems.append("changes.items: 需要 3 到 5 条")
        out = ""
        for i, c in enumerate(items):
            where = f"changes.items[{i}]"
            if c.get("kind") not in KIND_OF_CHANGE:
                self.problems.append(f"{where}: kind 只能是 {'、'.join(KIND_OF_CHANGE)}")
            if not str(c.get("text") or "").strip():
                self.problems.append(f"{where}: 缺少可复制的 text")
            out += (f'<div class="todo"><h3>{self.text(c.get("title"), where)} <span class="kind">{esc(c.get("kind"))}</span></h3>'
                    f'<p>{self.text(c.get("why"), where)}</p>{self.evidence(c.get("evidence"), where)}<pre>{esc(redact(str(c.get("text") or "")))}</pre></div>')
        return out

    def opening(self):
        numbers = self.f.get("numbers") or []
        if not 1 <= len(numbers) <= 5:
            self.problems.append("numbers: 需要 1 到 5 个")
        items = "".join(f'<li><b>{self.text("{{" + str(n.get("metric")) + "}}", "numbers")}</b><span>{self.text(n.get("label"), "numbers")}</span></li>' for n in numbers)
        tools = "、".join(c["tool"] for c in self.charts["coverage"] if c["owner"])
        return (f'<header><p class="range">AI 协作年报，{self.meta["since"].replace("-", ".")} 至 {self.meta["until"].replace("-", ".")}</p>'
                f'<h1>{self.text(self.f.get("headline"), "headline")}</h1><p class="scope">覆盖 {esc(tools)}。下面的结论只看本人亲手发起的会话，'
                f'自动任务和子 agent 另外计数。</p><ul class="nums">{items}</ul></header>')

    def top3(self):
        items = self.f.get("top3") or []
        if len(items) != 3:
            self.problems.append("top3: 需要正好 3 条")
        out = ""
        for i, t in enumerate(items, 1):
            where = f"top3[{i - 1}]"
            if not _HOLDER.search(str(t.get("title")) + str(t.get("body"))):
                self.problems.append(f"{where}: 至少要引用一个指标")
            out += (f'<div class="find"><i>{i}</i><div><h3>{self.text(t.get("title"), where)}</h3>{self.paragraphs(t.get("body"), where)}'
                    f'<p class="so">{self.text(t.get("so_what"), where + ".so_what")}</p>{self.evidence(t.get("evidence"), where)}</div></div>')
        return f'<section id="top3"><p class="topic">最重要的三个发现</p><h2>{self.text(self.f.get("top3_title"), "top3_title")}</h2>{out}</section>'

    def appendix(self, sources):
        c = self.charts
        since = datetime.strptime(self.meta["since"], "%Y-%m-%d")
        origin = "".join(f'<tr><td>{r["kind"]}</td><td>{esc(r["why"])}</td><td class="n">{r["n"]:,}</td></tr>' for r in c["origin"])
        cover = "".join(f'<tr><td>{esc(r["tool"])}</td>' + "".join(f'<td class="n{" opt" if k == "empty" else ""}">{r[k]:,}</td>' for k in KINDS)
                        + f'<td class="n opt">{r["first"]}</td><td class="n opt">{r["last"]}</td></tr>' for r in c["coverage"])
        late = [r for r in c["coverage"] if (datetime.strptime(r["first"], "%Y-%m-%d") - since).days > 45]
        notes = [f"{esc(r['tool'])} 在本机最早的会话是 {r['first']}。更早的可能没用过，也可能已被工具清理，趋势图开头偏低不能当成没用。" for r in late]
        notes += [f"{esc(r['tool'])} 有 {r['summary_only']} 个会话只能读到提示和摘要，看不到完整回复。" for r in c["coverage"] if r["summary_only"]]
        untimed = [r["tool"] for r in c["coverage"] if r["untimed"]]
        no_tokens = [r["tool"] for r in c["coverage"] if r["no_tokens"]]
        if untimed:
            notes.append(f"{esc('、'.join(untimed))} 有会话不带逐条时间，不计入时长、作息和并行度。")
        if no_tokens:
            notes.append(f"{esc('、'.join(no_tokens))} 没有 token 记录。")
        notes += ["工作类型、结果和摩擦由语言模型读会话摘要后判断，没有逐条人工核对；数量和比例由脚本统计。",
                  "存档不保留工具输出，工具报错次数会偏少，只供归类参考，不作为结论。",
                  "图中的相关关系不等于因果。没有做费用统计：订阅制用户按公开价估出来的费用参考意义不大。"]
        missed = [f"{esc(m['tool'])}：{esc(m['hint'])}" for m in sources.get("manual", [])]
        missed += [f"{esc(s['tool'])}：范围内有 {s['in_range']} 个文件，但没有读出会话" for s in sources.get("sources", []) if s["in_range"] and not s.get("sessions")]
        proof = "".join(f'<tr id="{sid}"><td class="d">{local(s["start"]):%Y-%m-%d}</td><td>{esc(s["tool"])}</td><td>{esc(self.labels[sid]["goal"])}<br><code>{esc(s["id"])}</code></td></tr>'
                        for sid in sorted(self.cited, key=lambda x: self.sessions[x]["start"]) for s in [self.sessions[sid]])
        li = lambda xs: "<ul>" + "".join(f"<li>{x}</li>" for x in xs) + "</ul>"
        return (f'<section class="app" id="appendix"><p class="topic">附录</p><h2>数字怎么来的，哪些没算进去</h2>'
                f'<h3>口径</h3>{li(["会话时长是相邻消息间隔之和，间隔超过 10 分钟只算 10 分钟。", "完成率 = 完成 ÷ 能看出结果的会话。返工率 = 出现理解错、走偏、结果有错、改过头或重复交代的会话占比。", f"样本少于 {MIN_N} 个的比例一律不写。", "同一句话因续接或分叉出现在几个会话里，只算一次。"])}'
                f'<h3>哪些算本人亲手发起</h3><table><thead><tr><th>归为</th><th>依据</th><th class="n">会话数</th></tr></thead><tbody>{origin}</tbody></table>'
                f'<h3>各来源覆盖情况</h3><table class="cov"><thead><tr><th>工具</th>' + "".join(f'<th class="n{" opt" if k == "empty" else ""}">{v}</th>' for k, v in KINDS.items())
                + f'<th class="n opt">最早</th><th class="n opt">最近</th></tr></thead><tbody>{cover}</tbody></table>'
                + (f"<h3>没有覆盖的来源</h3>{li(missed)}" if missed else "") + f"<h3>局限</h3>{li(notes)}"
                f'<h3>证据会话</h3><table><thead><tr><th>日期</th><th>工具</th><th>目标与会话编号</th></tr></thead><tbody>{proof}</tbody></table></section>')

    def body(self, sources):
        c = self.charts
        return "".join([
            self.opening(), self.top3(),
            self.section("focus", self.month_rows(c["projects"], "每个项目每个月发了多少条消息", "所有行共用一个刻度，深色是该项目最忙的月份。")),
            self.section("tools", self.matrix() + self.month_rows(c["tools"], "每个月的会话分给了谁", "柱高是当月占比，深色是该工具占比最高的月份，右侧是全年会话数。", share=True)),
            self.section("collab", self.heat() + self.runs() + self.length()),
            self.section("friction", self.friction() + self.theme_table()),
            self.section("results"), self.section("changes"), self.appendix(sources)])


def figure(caption, note, inner):
    return f"<figure><figcaption>{caption}<small>{note}</small></figcaption>{inner}</figure>"


def hbars(rows):
    return '<div class="hb">' + "".join(f'<span>{esc(n)}</span><i{"" if i == 0 or w == 1 else " class=thin"} style="width:{w * 100:.1f}%"></i><span>{esc(v)}</span>'
                                          for i, (n, w, v) in enumerate(rows)) + "</div>"


def build_html(data, findings, owners, labels, sources):
    report = Report(data, findings, owners, labels)
    body = report.body(sources)
    if report.problems:
        die("findings.json 没通过检查：\n  " + "\n  ".join(dict.fromkeys(report.problems)))
    demo = data["meta"].get("demo")
    page = (Path(__file__).parent.parent / "assets" / "template.html").read_text("utf-8")
    parts = {"TITLE": ("【示例数据】" if demo else "") + f"AI 协作年报 {data['meta']['since'][:4]}", "FOOT": "示例数据，非真实会话" if demo else "",
             "BANNER": '<div class="demo">示例数据：本页会话、项目和数字全部由脚本合成，只用来看版式</div>' if demo else "", "BODY": body}
    return re.sub(r"%%(\w+)%%", lambda m: parts[m[1]], page)


def find_chrome():
    paths = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Chromium.app/Contents/MacOS/Chromium",
             "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge", os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe")]
    return next((p for p in paths if os.path.exists(p)), None) or next(filter(None, map(shutil.which, ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"))), None)


def to_pdf(page, target):
    chrome = find_chrome()
    if not chrome:
        return "没找到 Chrome，请用浏览器打开 HTML 后打印成 PDF（页面自带打印样式）"
    target.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
        # Chrome 写完 PDF 后偶尔不退出，所以以文件是否生成为准
        try:
            subprocess.run([chrome, "--headless", "--disable-gpu", "--no-first-run", f"--user-data-dir={profile}", "--no-pdf-header-footer",
                            f"--print-to-pdf={target}", page.as_uri()], capture_output=True, timeout=120)
        except subprocess.TimeoutExpired:
            pass
    return f"PDF：{target}" if target.exists() and target.stat().st_size else "Chrome 没有生成 PDF，请用浏览器打开 HTML 后打印"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", help="输出目录，默认本次运行目录")
    ap.add_argument("--no-pdf", action="store_true")
    a = ap.parse_args()
    run, _, rows = load_sessions()
    owners, labels = complete_labels(rows)
    data, findings = load_json(run / "metrics.json"), load_json(run / "findings.json")
    if not data or not findings:
        die(f"缺少 metrics.json 或 findings.json（应在 {run}）")
    if data["values"]["sessions.owner"]["value"] != len(owners) or data["values"]["sessions.all"]["value"] != len(rows):
        die("会话数据在算指标之后变过，请重跑 analyze.py metrics")
    out = Path(a.out).expanduser().resolve() if a.out else run
    out.mkdir(parents=True, exist_ok=True)
    page = out / "report.html"
    page.write_text(build_html(data, findings, owners, labels, load_json(run / "sources.json", {})), "utf-8")
    print(f"HTML：{page}（{page.stat().st_size / 1024:.0f} KB）")
    if not a.no_pdf:
        print(to_pdf(page, out / "report.pdf"))


if __name__ == "__main__":
    main()
