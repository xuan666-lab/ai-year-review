#!/usr/bin/env python3
"""量出每次请求从发出到做完用了多久，写进本次运行目录的 turns.json。

一次请求从你发出消息算起，到它引出的最后一轮结束为止：等后台任务、子 agent、worker 和等你回话都算在内。
“继续”“进度”这类短句并进原来的请求；拼得不对的，读过内容后在 settings.json 的 requests 里写明起止。直接读会话原文件（只读），目前支持 Claude Code 和 Codex，只输出时间，不输出内容。
"""
import json, re, shutil, subprocess, sys
from bisect import bisect_right
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from analyze import load_sessions
from common import WORK, epoch, load_json, save_json

WEAK = 2 * 3600                     # 来历不明的唤醒，隔这么久就不当成同一件事
SERVICE = 12 * 3600                 # shortcut: 后台命令隔这么久才退出，按常驻服务算，不当成在等它；真有单条命令要跑更久时再调大
SILENT = 2 * 3600                   # 一轮之内这么久没有任何记录，多半是电脑休眠或在等人点确认，不算在干活
GO = re.compile(r"^\s*(请?继续|接着|暂停|go on|continue)|^\s*(ok|好[的了]?|可以|是的|对|确认|同意|yes)[\s,.!，。！]*$", re.I)   # 催一句、应一声，不算新请求
STATUS = re.compile(r"进度|跑了多少|还有多少|怎么样了|到哪|还在.{0,6}[吗么]|好了[吗么没]|完成了[吗么没]|多久")              # 问进度也不算
OTHER = re.compile(r"\s*(You have \d+ orchestration message|Another Claude session sent)")   # 旧版记录没标来源，靠开头认
MAIL = re.compile(r"\s*────\s*From: .*?\((\S+?)\)")   # Orca 里 worker 的来信
GOAL = b'<codex_internal_context source=\\"goal\\"'      # Codex 目标模式自己接着干


def near(prompts, t):
    return next((prompts[round(t) + i] for i in (0, -1, 1) if round(t) + i in prompts), None)


def claude_events(lines, prompts):
    """原始记录 -> [(时刻, 种类, 附带)]。种类：H 人发的，W/M/w 后台任务唤醒、worker 来信（都附启动时刻）、来历不明的唤醒，G 目标模式续跑，C 额度恢复后自动续跑，a 在干活，E 正常结束，X 被打断，Q 与请求无关的唤醒。"""
    events, asked, launched = [], {}, {}
    for line in lines:
        if not any(k in line for k in (b'"turn_duration"', b'"type":"assistant"', b'"type":"user"')):
            continue
        d = json.loads(line)
        t = epoch(d.get("timestamp"))
        if t is None or d.get("isSidechain"):
            continue
        if d.get("subtype") == "turn_duration":
            events.append((t, "E", None))
        elif d.get("type") == "assistant":
            events.append((t, "a", None))
            for c in d["message"].get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_use":
                    launched[c["id"]] = t
                    if c.get("name") in ("AskUserQuestion", "ExitPlanMode"):
                        asked[c["id"]] = t
            if d["message"].get("stop_reason") == "end_turn":
                events.append((t, "E", None))
        elif d.get("type") == "user":
            content = d["message"]["content"]
            parts = [{"type": "text", "text": content}] if isinstance(content, str) else [c for c in content if isinstance(c, dict)]
            results = [c for c in parts if c.get("type") == "tool_result"]
            if results:
                away = max((t - asked.pop(c["tool_use_id"]) for c in results if c.get("tool_use_id") in asked), default=0)
                events.append((t, "a", away))
                continue
            text = " ".join(c.get("text", "") for c in parts)
            kind = d["origin"].get("kind") if isinstance(d.get("origin"), dict) else None
            if text.startswith("[Request interrupted"):
                events.append((t, "X", None))
            elif kind == "task-notification":
                call = re.search(r"<tool-use-id>(\S+?)</tool-use-id>", text)
                since = launched.get(call and call[1])
                events.append((t, "Q" if re.search(r"<status>(stopped|killed)<", text) else "W" if since else "w", since))
            elif kind == "auto-continuation":
                events.append((t, "C", None))
            elif kind == "peer" or OTHER.match(text):
                events.append((t, "w", None))
            elif d.get("promptSource") == "system":
                events.append((t, "Q", None))
            elif not d.get("isMeta") and (kind == "human" or near(prompts, t) is not None):
                events.append((t, "H", near(prompts, t) or ""))
    return events


def codex_events(lines, prompts):
    events, stamp, met = [], re.compile(rb'\{"timestamp":"([^"]+)"'), {}
    writers = {m[1].encode() for m in map(MAIL.match, prompts.values()) if m}
    for line in lines:
        head = line[:400]
        kind = next((k for k, marks in (("E", (b'"task_complete"', b'"turn_complete"')), ("X", (b'"turn_aborted"',)), ("S", (b'"task_started"', b'"turn_started"')),
                                        ("U", (b'"role":"user"',)), ("", (b'"role":"developer"',)), ("a", (b'"response_item"',))) if any(m in head for m in marks)), "")
        m = stamp.match(head)
        if not kind or not m:
            continue
        t, extra = epoch(m[1].decode()), None
        if kind == "a" and b'_call"' in head and b" send " in line:
            for w in [w for w in writers if w not in met and w in line]:
                met[w] = t                                             # 头一次给这个 worker 发话，就是派它的时候
        elif kind == "U":
            extra = near(prompts, t)
            if GOAL in line[:900]:
                kind, extra = "G", None
            elif extra is None:
                continue
            elif mail := MAIL.match(extra):
                extra = met.get(mail[1].encode())
                kind = "M" if extra else "w"
            else:
                kind, extra = ("Q", None) if extra.lstrip().startswith("[Orca rules update") else ("H", extra)
        events.append((t, kind, extra))
    return events


def cut_turns(events):
    """事件 -> 一轮一轮：{kind, start, end, ok, away, said, since}。"""
    turns, cur, last = [], None, 0
    new = lambda t, k, x: {"kind": k, "start": t, "said": x if k == "H" else None, "since": x if k in "WM" else None, "away": 0, "busy": False}

    def close(t, ok):
        nonlocal cur
        turns.append({**cur, "end": t, "ok": ok})
        cur = None

    for t, k, x in sorted(events, key=lambda e: (e[0], "QSGCMWwHaEX".index(e[1]))):
        if cur is None:
            if k in "SHWMGCwQ":
                cur = new(t, k, x)
            elif k in "aE" and turns and t - turns[-1]["end"] < 120:   # 收尾钩子之后又接着说了几句
                turns[-1]["end"] = t
        elif k in "aEX":
            gap = t - last
            cur["away"] += max(x or 0, gap if gap > SILENT else 0) if k == "a" else gap if gap > SILENT else 0
            if k == "a":
                cur["busy"] = True
            else:
                close(t, k == "E")
        elif not cur["busy"] and cur["kind"] in "SQw":                 # 系统消息先到，真正的触发者后到
            cur = new(t, k, x)
        elif k == "C" or k not in "S" and t - last > SILENT:           # 上一轮没有收尾就断了
            close(last, False)
            cur = new(t, k, x)
        last = t
    if cur:
        close(last, False)
    return turns


def total(ask):
    return {"start": ask[0]["start"], "end": ask[-1]["end"], "took": ask[-1]["end"] - ask[0]["start"], "ok": ask[-1]["ok"],
            "work": sum(turn["end"] - turn["start"] - turn["away"] for turn in ask)}


def chain(turns, events=()):
    """把每一轮归到引出它的那次请求 -> [{start, end, took, work, ok}]，秒。

    后台任务和 worker 的来信归到启动它们的那次请求，哪怕中间你又交代了别的事。"""
    asks, owner, cur = [], [], None
    begins = [turn["start"] for turn in turns]
    for turn in turns:
        kind, mine = turn["kind"], None
        idle = lambda ask: turn["start"] - ask[-1]["end"]
        if kind == "H":
            said = turn["said"] or ""
            mine = cur if cur and len(said) <= 16 and (GO.search(said) or STATUS.search(said)) else []
            if not mine:
                asks.append(mine)
            cur = mine
        elif kind in "GC":
            mine = cur
        elif kind in "WM":
            at = bisect_right(begins, turn["since"]) - 1
            mine = owner[at] if 0 <= at < len(owner) else None
            if mine and kind == "W" and idle(mine) > SERVICE:
                mine = None
        elif kind in "wS" and cur and idle(cur) <= WEAK:
            mine = cur
        owner.append(mine)
        if mine is not None:
            mine.append(turn)
    def running(ask, a, b):
        """a 轮结束后、b 轮开始时，这次请求启动的东西还有没回来的。"""
        return any(k in "WMQ" and x and ask[0]["start"] <= x <= a["end"] and b["start"] <= t and (k == "M" or t - x <= SERVICE) for t, k, x in events)

    out = []
    for ask in asks:
        # 活已经干完，事后问一句进度，不算还在做；问完又干了一阵的算
        while len(ask) > 1 and ask[-1]["kind"] == "H" and not GO.search(ask[-1]["said"]) and ask[-1]["end"] - ask[-1]["start"] < 600 and not running(ask, *ask[-2:]):
            ask.pop()
        out.append(total(ask))
    return out


def measure(job):
    source, path, prompts, checked = job
    if path.endswith(".zst"):
        raw = subprocess.run(["zstd", "-dqc", path], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, check=True).stdout.split(b"\n")
    else:
        raw = Path(path).read_bytes().split(b"\n")
    events = (claude_events if source == "claude" else codex_events)(raw, prompts)
    turns = cut_turns(events)
    if not checked:
        return chain(turns, events)
    begin, end = epoch(checked["from"]), epoch(checked["to"])
    inside = [turn for turn in turns if begin <= turn["start"] <= end]
    if not inside:
        raise SystemExit(f"settings.json 里 requests 写的起止对不上会话：{checked}")
    return [{**total(inside), "ok": True, "goal": checked["goal"]}] + chain([turn for turn in turns if turn not in inside], events)


def source_files():
    home, found = Path.home(), {}
    for p in (home / ".claude/projects").glob("*/*.jsonl"):
        found["claude", p.stem] = str(p)
    for folder in ("sessions", "archived_sessions"):
        for p in (home / ".codex" / folder).glob("**/rollout-*.jsonl*"):
            if p.suffix != ".zst" or shutil.which("zstd"):
                found["codex", p.name.split(".jsonl")[0][-36:]] = str(p)
    return found


def main():
    run, _, rows = load_sessions()
    files, checked = source_files(), load_json(WORK / "settings.json", {}).get("requests", {})
    owners = [s for s in rows if s["kind"] == "owner" and s["source"] in ("claude", "codex")]
    jobs = [(s["sid"], (s["source"], files[s["source"], s["id"].split(":")[-1]], {p["t"]: p["text"][:200] for p in s["prompts"] if p["t"]}, checked.get(s["sid"])))
            for s in owners if (s["source"], s["id"].split(":")[-1]) in files]
    with ProcessPoolExecutor() as pool:
        done = [(sid, r) for (sid, _), got in zip(jobs, pool.map(measure, [j for _, j in jobs])) for r in got]
    finished = [{"sid": sid, **{k: v if k == "goal" else round(v) for k, v in r.items() if k != "ok"}} for sid, r in done if r["ok"]]
    save_json(run / "turns.json", {"requests": sorted(finished, key=lambda r: -r["took"]), "unfinished": len(done) - len(finished),
                                   "sessions": len(jobs), "missing": len(owners) - len(jobs)})
    print(f"量了 {len(jobs)} 个会话里的 {len(finished)} 次请求（另有 {len(done) - len(finished)} 次被打断或没有收尾，不算）；{len(owners) - len(jobs)} 个会话找不到原文件")


if __name__ == "__main__":
    main()
