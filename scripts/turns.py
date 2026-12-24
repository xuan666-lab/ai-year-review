#!/usr/bin/env python3
"""量出每次请求从发出到做完用了多久，写进本次运行目录的 turns.json。

一次请求从你发出消息算起，到它引出的最后一轮结束为止：等后台任务、子 agent 和派出去的 worker 都算在内，
等你回答问题的时间不算。直接读会话原文件（只读），目前支持 Claude Code 和 Codex，只输出时间，不输出内容。
"""
import json, re, shutil, subprocess, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from analyze import load_sessions
from common import epoch, save_json

WEAK, FIRST = 2 * 3600, 12 * 3600   # 两轮之间最多等多久还算同一件事：来历不明的唤醒 / 头一次来信的 worker。它自己启动的后台任务、来过信的 worker 不设上限
SILENT = 2 * 3600                   # 一轮之内这么久没有任何记录，多半是电脑休眠或在等人点确认，不计入
NUDGE = re.compile(r"进度|跑了多少|还有多少|怎么样了|到哪|好了[吗么没]|完成了[吗么没]|多久")   # 催进度不算新请求
OTHER = re.compile(r"\s*(You have \d+ orchestration message|Another Claude session sent)")   # 旧版记录没标来源，靠开头认
MAIL = re.compile(r"\s*────\s*From: (\S+)")   # Orca 里 worker 的来信


def near(prompts, t):
    return next((prompts[round(t) + i] for i in (0, -1, 1) if round(t) + i in prompts), None)


def claude_events(lines, prompts):
    """原始记录 -> [(时刻, 种类, 附带)]。种类：H 人发的，W/w 后台任务唤醒（可靠，附启动时刻和来信人/来历不明），a 在干活，E 正常结束，X 被打断，Q 与请求无关的唤醒。"""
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
                if re.search(r"<status>(stopped|killed)<", text):
                    events.append((t, "Q", None))
                else:
                    events.append((t, "W", (launched.get(call and call[1]), None)) if "<status>completed<" in text else (t, "w", None))
            elif kind in ("peer", "auto-continuation") or OTHER.match(text):
                events.append((t, "w", None))
            elif d.get("promptSource") == "system":
                events.append((t, "Q", None))
            elif not d.get("isMeta") and (kind == "human" or near(prompts, t) is not None):
                events.append((t, "H", near(prompts, t) or ""))
    return events


def codex_events(lines, prompts):
    events, stamp = [], re.compile(rb'\{"timestamp":"([^"]+)"')
    for line in lines:
        head = line[:400]
        kind = next((k for k, marks in (("E", (b'"task_complete"', b'"turn_complete"')), ("X", (b'"turn_aborted"',)), ("S", (b'"task_started"', b'"turn_started"')),
                                        ("U", (b'"role":"user"',)), ("", (b'"role":"developer"',)), ("a", (b'"response_item"',))) if any(m in head for m in marks)), "")
        m = stamp.match(head)
        if not kind or not m:
            continue
        t, said = epoch(m[1].decode()), None
        if kind == "U":
            said = near(prompts, t)
            if said is None:
                continue
            kind = "W" if MAIL.match(said) else "Q" if said.lstrip().startswith("[Orca rules update") else "H"
        events.append((t, kind, said if kind == "H" else (t, MAIL.match(said)[1]) if kind == "W" else None))
    return events


def cut_turns(events):
    """事件 -> 一轮一轮：{kind, start, end, ok, away, said, since, sender}。"""
    turns, cur, last = [], None, 0
    new = lambda t, k, x: {"kind": k, "start": t, "said": x if k == "H" else None, **dict(zip(("since", "sender"), x if k == "W" else (None, None))), "away": 0, "busy": False}

    def close(t, ok):
        nonlocal cur
        turns.append({**cur, "end": t, "ok": ok})
        cur = None

    for t, k, x in sorted(events, key=lambda e: (e[0], "QSWwHaEX".index(e[1]))):
        if cur is None:
            if k in "SHWwQ":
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
        elif k == "H" and t - last > SILENT:                           # 上一轮没有收尾就断了
            close(last, False)
            cur = new(t, k, x)
        last = t
    if cur:
        close(last, False)
    return turns


def chain(turns):
    """把被后台任务唤醒的轮接到引出它的请求后面 -> [{start, end, took, work, ok}]，秒。"""
    out, live, held, heard = [], None, None, set()
    for turn in turns:
        length = turn["end"] - turn["start"] - turn["away"]
        if turn["kind"] == "H":
            if live and turn["said"] and len(turn["said"]) <= 16 and NUDGE.search(turn["said"]) and turn["ok"]:
                held = (held or 0) + length                            # 先记着，后面真有后台任务回来才算没做完
                continue
            live, held = {"start": turn["start"], "end": turn["end"], "took": length, "work": length, "ok": turn["ok"]}, None
            heard = set()
            out.append(live)
            if not turn["ok"]:
                live = None
            continue
        if not live:
            continue
        wait = turn["start"] - live["end"]
        own = turn["kind"] == "W" and turn["since"] is not None and turn["since"] >= live["start"]
        limit = WEAK if not own else FIRST if turn["sender"] and turn["sender"] not in heard else float("inf")
        if turn["kind"] == "Q" or wait > limit:
            live = None
            continue
        heard.add(turn["sender"])
        live.update(end=turn["end"], took=live["took"] + wait + length, work=live["work"] + length + (held or 0), ok=turn["ok"])
        held = None
        if not turn["ok"]:
            live = None
    return out


def measure(job):
    source, path, prompts = job
    if path.endswith(".zst"):
        raw = subprocess.run(["zstd", "-dqc", path], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, check=True).stdout.split(b"\n")
        return chain(cut_turns(codex_events(raw, prompts)))
    with open(path, "rb") as f:
        return chain(cut_turns((claude_events if source == "claude" else codex_events)(f, prompts)))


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
    files = source_files()
    owners = [s for s in rows if s["kind"] == "owner" and s["source"] in ("claude", "codex")]
    jobs = [(s["sid"], (s["source"], files[s["source"], s["id"].split(":")[-1]], {p["t"]: p["text"][:200] for p in s["prompts"] if p["t"]}))
            for s in owners if (s["source"], s["id"].split(":")[-1]) in files]
    with ProcessPoolExecutor() as pool:
        done = [(sid, r) for (sid, _), got in zip(jobs, pool.map(measure, [j for _, j in jobs])) for r in got]
    finished = [{"sid": sid, **{k: round(v) for k, v in r.items() if k != "ok"}} for sid, r in done if r["ok"]]
    save_json(run / "turns.json", {"requests": sorted(finished, key=lambda r: -r["took"]), "unfinished": len(done) - len(finished),
                                   "sessions": len(jobs), "missing": len(owners) - len(jobs)})
    print(f"量了 {len(jobs)} 个会话里的 {len(finished)} 次请求（另有 {len(done) - len(finished)} 次被打断或没有收尾，不算）；{len(owners) - len(jobs)} 个会话找不到原文件")


if __name__ == "__main__":
    main()
