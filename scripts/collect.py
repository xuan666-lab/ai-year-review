#!/usr/bin/env python3
"""盘点本机 AI 工具，并用 agentsview 采集成归一化会话。

  collect.py inventory [--since 2026-01-01] [--until 2026-12-31]   只看文件名、大小、时间，不读内容
  collect.py import --type chatgpt|claude-ai|gemini-apps <文件>     导入官方导出包
  collect.py sync [--since ...] [--until ...] [--tz Asia/Shanghai]  采集（增量），写 sessions.jsonl
"""
import argparse, glob, hashlib, json, os, re, shutil, sqlite3, subprocess, sys, time
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from common import (WORK, clean_prompt, clean_reply, day_start, die, epoch, load_json, local, redact, save_json,
                    set_tz, work_dir, write_jsonl)

AGENTSVIEW = "agentsview@0.52.0"  # 换版本前先用样本核对 REQUIRED 里的表结构
BATCH = 40          # 与 analyze.py 一致，只用来估批数
GAP = 600           # 两条消息间隔超过 10 分钟，超出部分不算在干活
BUCKET = 300        # 并行度按 5 分钟一格统计

NAMES = {"claude": "Claude Code", "codex": "Codex", "cowork": "Claude Cowork", "cursor": "Cursor", "cursor-ide": "Cursor",
         "antigravity": "Antigravity", "antigravity-cli": "Antigravity", "opencode": "OpenCode", "omp": "OMP", "pi": "Pi",
         "grok": "Grok", "kimi": "Kimi", "kimi-work": "Kimi Work", "workbuddy": "WorkBuddy", "codebuddy": "CodeBuddy",
         "qoder": "Qoder", "trae": "Trae", "traex": "Trae CLI", "gemini": "Gemini CLI", "factory": "Factory", "amp": "Amp",
         "goose": "Goose", "chatgpt": "ChatGPT", "claude-ai": "Claude.ai", "gemini-apps": "Gemini", "copilot": "Copilot CLI",
         "vscode-copilot": "Copilot", "windsurf": "Windsurf", "qclaw": "QClaw", "openclaw": "OpenClaw", "qwen": "Qwen Code",
         "iflow": "iFlow", "zcode": "ZCode", "kiro": "Kiro", "hermes": "Hermes"}

# 主会话文件的位置；没列的工具按 *.jsonl 粗略计数
MAIN = {"claude": "*/*.jsonl", "codex": "**/rollout-*.jsonl*", "grok": "*/*/summary.json", "kimi": "*/*/context.jsonl",
        "antigravity-cli": "conversations/*.db", "antigravity": "conversations/*.db", "amp": "T-*.json", "goose": "*.db",
        "cursor": "*/agent-transcripts/**/*.*", "workbuddy": "*/*.jsonl", "codebuddy": "*/*.jsonl", "gemini": "tmp/*/chats/*.json*",
        "openclaw": "*/sessions/*.jsonl", "qclaw": "*/sessions/*.jsonl"}

# 发现了也不能自动读的来源：(名称, 路径, 怎么办)
APP = "Library/Application Support/"
MANUAL = [
    ("豆包 / 豆包工作", [".doubao", APP + "Doubao", APP + "DoubaoWork"], "没有公开的本地会话格式，请导出或复制对话，转成通用导入格式"),
    ("ChatGPT 桌面版", [APP + "com.openai.chat/conversations-*"], "本地数据读不了，在 ChatGPT 设置里导出数据后导入"),
    ("LM Studio", [".lmstudio/conversations/*.json"], "格式简单，可由 agent 转成通用导入格式"),
    ("Goose 旧版会话", [".local/share/goose/sessions/*.jsonl"], "旧的 JSONL 格式不再支持，可转成通用导入格式"),
    ("Antigravity 加密会话", [".gemini/antigravity/conversations/*.pb", ".gemini/antigravity-cli/conversations/*.pb"], "加密的 .pb 文件读不出完整对话"),
    ("元宝", [APP + "com.tencent.yuanbao"], "未确认本地会话格式，请导出或复制后导入"),
    ("Manus", [APP + "Manus"], "未确认本地会话格式，请导出后导入"),
    ("MiniMax", [APP + "MiniMax"], "未确认本地会话格式，请导出后导入"),
    ("LobeHub", [APP + "LobeHub"], "在话题菜单里导出 JSON 或文本，再转成通用导入格式"),
    ("Cherry Studio", [APP + "CherryStudio"], "导出 Markdown，再转成通用导入格式"),
    ("Kimi 桌面版", [APP + "kimi-desktop"], "只有 Kimi Work 的本地会话能读；网页对话请导出后导入"),
    ("Perplexity", [APP + "Perplexity", APP + "ai.perplexity.macv3"], "未确认本地会话格式，请导出后导入"),
]

REQUIRED = {
    "sessions": "id project agent entrypoint session_kind session_name display_name started_at ended_at file_mtime "
                "relationship_type relationship_inferred is_automated tool_failure_signal_count total_output_tokens "
                "has_total_output_tokens cwd transcript_fidelity deleted_at",
    "messages": "session_id ordinal role content timestamp is_system prompt_source model token_usage claude_message_id",
    "tool_calls": "session_id message_id",
}


# ---------- agentsview ----------
def postponed(log):
    """同步以失败退出、但没有一个文件读失败时，返回留待重试的会话数；其他情况返回 0。

    上级会话已不在本机的分叉会话会一直留待重试，agentsview 因此每次都返回失败，其实其余会话都已写入。"""
    failed = re.findall(r"file sync: .*?(\d+) failed\)", log)
    errors = re.findall(r"sync operation: .*?\berrors=(\d+)", log)
    waiting = re.findall(r"sync: (\d+) sessions? needs? retry", log)
    return int(waiting[-1]) if waiting and failed and not any(map(int, failed + errors)) else 0


def agentsview(*args, capture=False):
    if not shutil.which("uvx"):
        die("需要 uv（提供 uvx 命令）来运行固定版本的 agentsview，安装方法见 https://docs.astral.sh/uv/")
    data = work_dir() / "agentsview"
    data.mkdir(exist_ok=True)
    config = data / "config.toml"
    if not config.exists():
        # transcripts：只存对话和工具名，不存工具输入输出，体积小很多，也少留一份敏感内容
        config.write_text('archive_content = "transcripts"\ndisable_update_check = true\n\n[agents.workbuddy]\n'
                          'dirs = ["~/.workbuddy/projects", "~/.workbuddy-ai/projects"]\n')
    env = {**os.environ, "AGENTSVIEW_DATA_DIR": str(data), "AGENTSVIEW_NO_DAEMON": "1", "AGENTSVIEW_TELEMETRY_ENABLED": "0"}
    log = data / "debug.log"
    before = log.stat().st_size if log.exists() else 0
    r = subprocess.run(["uvx", AGENTSVIEW, *args], env=env, text=True, stdout=subprocess.PIPE if capture else None)
    if r.returncode and args[0] == "sync" and log.exists():
        written = log.read_bytes()
        n = postponed(written[before if before <= len(written) else 0:].decode("utf-8", "replace"))   # 日志轮转后从头读
        if n:
            print(f"有 {n} 个会话没读完整，多半是它的上级会话已不在本机；其余会话都已读入，继续。上面的 fatal 可以忽略。")
            return r.stdout
    if r.returncode:
        die(f"agentsview {args[0]} 失败（退出码 {r.returncode}），上面有它的报错")
    return r.stdout


def open_archive():
    path = WORK / "agentsview" / "sessions.db"
    if not path.exists():
        die(f"没找到 {path}，agentsview 没有写出数据")
    db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    for table, columns in REQUIRED.items():
        have = {row[1] for row in db.execute(f"pragma table_info({table})")}
        missing = set(columns.split()) - have
        if missing:
            die(f"agentsview 的表结构变了：{table} 缺少 {', '.join(sorted(missing))}。请核对 {AGENTSVIEW} 后再改 REQUIRED")
    return db


# ---------- 盘点 ----------
def scan(base, pattern):
    """只取文件属性，不打开文件。返回 [(大小, 修改时间)]。"""
    out = []
    for p in glob.iglob(pattern, root_dir=base, recursive=True, include_hidden=True):
        try:
            st = os.stat(os.path.join(base, p))
        except OSError:
            continue
        if os.path.isfile(os.path.join(base, p)):
            out.append((st.st_size, st.st_mtime))
    return out


def inventory(since, until):
    home, rows, manual = Path.home(), [], []
    for agent in json.loads(agentsview("source", "list", "--json", capture=True))["agents"]:
        key, dirs = agent["type"], [d for d in agent.get("default_dirs") or [] if (home / d).is_dir()]
        if key == "workbuddy" and (home / ".workbuddy-ai/projects").is_dir():
            dirs.append(".workbuddy-ai/projects")
        files, dbs = [], []
        for d in dirs:
            if key in ("cursor-ide", "vscode-copilot", "windsurf", "trae"):
                dbs += scan(home / d, "**/state.vscdb")
                continue
            files += scan(home / d, MAIN.get(key, "**/*.jsonl"))
            if key not in MAIN:
                dbs += scan(home / d, "*.db")
        if not files and not dbs:
            continue
        inside = [f for f in files if since <= f[1] < until]
        every = files + dbs
        rows.append({"key": key, "tool": NAMES.get(key, agent["display_name"]), "dirs": dirs, "files": len(files),
                     "in_range": len(inside), "databases": len(dbs), "mb": round(sum(f[0] for f in every) / 1e6, 1),
                     "first": min(f[1] for f in every), "last": max(f[1] for f in every)})
    for name, paths, hint in MANUAL:
        found = [p for p in paths if glob.glob(str(home / p), include_hidden=True)]
        if found:
            manual.append({"tool": name, "paths": found, "hint": hint})
    imports = sorted(p.name for p in (WORK / "imports").glob("*.jsonl"))
    return {"sources": sorted(rows, key=lambda r: -r["in_range"]), "manual": manual, "imports": imports}


def print_inventory(inv, since, until):
    print(f"时间范围 {local(since):%Y-%m-%d} 至 {local(until - 1):%Y-%m-%d}\n\n可自动读取：")
    print("| 工具 | 会话文件 | 范围内 | 大小 MB | 文件时间 |\n|---|---|---|---|---|")
    for r in inv["sources"]:
        db = f" + {r['databases']} 个数据库" if r["databases"] else ""
        print(f"| {r['tool']}（{r['key']}） | {r['files']}{db} | {r['in_range']} | {r['mb']} | {local(r['first']):%Y-%m-%d} ~ {local(r['last']):%Y-%m-%d} |")
    if inv["manual"]:
        print("\n发现了但不能自动读取：")
        for m in inv["manual"]:
            print(f"- {m['tool']}（~/{m['paths'][0]}）：{m['hint']}")
    if inv["imports"]:
        print("\n导入目录里已有：" + "、".join(inv["imports"]))
    total, mb = sum(r["in_range"] for r in inv["sources"]), sum(r["mb"] for r in inv["sources"])
    free = shutil.disk_usage(WORK.parent if WORK.parent.exists() else Path.home()).free / 1e9
    print(f"\n预计扫描 {mb / 1000:.1f} GB，其中范围内约 {total} 个会话文件（数据库里的会话要同步后才数得出）。"
          f"\n归类批数上限约 {-(-total // BATCH)} 批（每批 {BATCH} 个）；去掉自动化会话后通常会少很多，analyze.py prepare 会给准确数字。"
          f"\n磁盘剩余 {free:.0f} GB，存档预计占原始大小的三分之一到一倍（工具输出越多，占比越小）。")


# ---------- 归一 ----------
def activity(times):
    """按时间排好的消息时刻 -> 干活秒数（间隔最多算 GAP）。"""
    return sum(min(b - a, GAP) for a, b in zip(times, times[1:]))


def build(meta, messages, since, until, seen):
    """meta + [(角色, 时刻|None, 正文, 是否系统消息, 工具调用数)] -> 归一化会话；范围内没有内容返回 None。"""
    start = meta.pop("fallback_time")
    stamped = [m[1] for m in messages if m[1]]
    timed = len(stamped) >= max(1, len(messages) // 2)
    if stamped:
        start = min(stamped)
    if start is None or start >= until or (max(stamped, default=start) < since):
        return None
    prompts, runs, times, last, tools, had = [], [], [], "", 0, 0
    turn = []

    def close():
        if prompts and len(turn) > 1 and timed:
            runs.append(round(activity(turn)))

    for role, ts, text, system, calls in messages:
        if ts is not None and not since <= ts < until:
            continue
        if ts:
            times.append(ts)
        if role == "user" and not system:
            body = clean_prompt(text or "")
            if body:
                had += 1
                # 续接、分叉、重放会把旧消息原样抄进新会话，同一时刻同一句话只算一次
                mark = hashlib.md5(f"{ts}|{body[:500]}".encode()).digest() if ts else None
                if mark is None or mark not in seen:
                    seen.add(mark)
                    close()
                    turn = [ts] if ts else []
                    prompts.append({"t": ts and round(ts), "n": len(body), "text": redact(body[:6000])[:4000]})
                    continue
        elif role == "assistant":
            tools += calls
            last = clean_reply(text or "") or last
        if ts:
            turn.append(ts)
    close()
    times.sort()
    first = prompts[0]["t"] if prompts and prompts[0]["t"] else (times[0] if times else max(start, since))
    return {**meta, "sid": "s-" + hashlib.sha1(meta["id"].encode()).hexdigest()[:8], "start": round(first),
            "end": round(times[-1] if times else first), "timed": timed, "prompts": prompts, "copied": had > 0 and not prompts,
            "runs": runs, "active": round(activity(times)) if timed else None, "tools": tools,
            "buckets": sorted({int(t // BUCKET) for t in times}) if timed else [], "last": redact(last)[-600:]}


def tokens_used(rows, since, until, seen):
    """范围内读入、缓存和输出的 token 合计；没有记录返回 None。续接时抄进新会话的旧消息只算一次。"""
    total = None
    for r in rows:
        ts = epoch(r["timestamp"])
        if not r["token_usage"] or (ts is not None and not since <= ts < until):
            continue
        try:
            usage = json.loads(r["token_usage"])
        except ValueError:
            continue
        total = total or 0
        mark = ("token", r["claude_message_id"] or f"{ts}|{r['token_usage']}")
        if mark not in seen:
            seen.add(mark)
            total += sum(usage.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"))
    return total


def project_name(name):
    """哈希目录、纯日期目录和主目录都不是真正的项目名。"""
    return "" if re.fullmatch(r"[0-9a-f]{32}|[\d_-]+", name) or name == Path.home().name else redact(name)


def from_archive(since, until, seen):
    db = open_archive()
    db.row_factory = sqlite3.Row
    calls = dict(((s, m), n) for s, m, n in db.execute("select session_id, message_id, count(*) from tool_calls group by 1, 2"))
    sessions = db.execute("select * from sessions where deleted_at is null order by coalesce(started_at, ''), id").fetchall()
    for s in sessions:
        begin, end = epoch(s["started_at"]), epoch(s["ended_at"])
        fallback = begin or (s["file_mtime"] and s["file_mtime"] / 1e9)
        if (begin and begin >= until) or (end and end < since):
            continue
        rows = db.execute("select id, role, timestamp, is_system, prompt_source, model, token_usage, claude_message_id, case when role='user' then substr(content, 1, 60000) "
                          "else substr(content, -1500) end as body from messages where session_id=? order by ordinal", (s["id"],)).fetchall()
        meta = {"id": s["id"], "tool": NAMES.get(s["agent"], s["agent"]), "source": s["agent"],
                "title": redact(s["display_name"] or s["session_name"] or "")[:120], "project": project_name(s["project"] or ""),
                "cwd": redact(s["cwd"] or ""), "errors": s["tool_failure_signal_count"], "summary_only": s["transcript_fidelity"] == "summary",
                "tokens": s["total_output_tokens"] if s["has_total_output_tokens"] else None,
                "used": tokens_used(rows, since, until, seen),
                "model": next((r["model"] for r in reversed(rows) if r["model"]), ""), "fallback_time": fallback,
                "sig": {"rel": s["relationship_type"], "inferred": s["relationship_inferred"], "entry": s["entrypoint"],
                        "kind": s["session_kind"], "auto": s["is_automated"],
                        "sdk": any(r["prompt_source"] == "sdk" for r in rows)}}
        yield build(meta, [(r["role"], epoch(r["timestamp"]), r["body"], r["is_system"], calls.get((s["id"], r["id"]), 0)) for r in rows],
                    since, until, seen)


def parse_import(path):
    """读一个通用导入文件，返回 {(工具, 会话id): [消息]}；格式不对时指出是哪一行。"""
    groups = defaultdict(list)
    with open(path, encoding="utf-8-sig") as f:
        for n, line in enumerate(f, 1):
            if not line.strip():
                continue
            where = f"{Path(path).name} 第 {n} 行"
            try:
                m = json.loads(line)
            except ValueError:
                raise ValueError(f"{where}不是合法 JSON")
            missing = [k for k in ("tool", "session", "role", "text") if not isinstance(m, dict) or not str(m.get(k) or "").strip()]
            if missing:
                raise ValueError(f"{where}缺少字段：{'、'.join(missing)}")
            if m["role"] not in ("user", "assistant"):
                raise ValueError(f"{where}的 role 只能是 user 或 assistant")
            m["ts"] = epoch(m.get("time"))
            if m["ts"] is None:
                raise ValueError(f"{where}的 time 缺失或无法识别，应为 ISO 8601，例如 2026-03-05T14:20:00+08:00")
            groups[str(m["tool"]), str(m["session"])].append(m)
    return groups


def from_imports(since, until, seen):
    for path in sorted((WORK / "imports").glob("*.jsonl")):
        for (tool, sid), ms in parse_import(path).items():
            ms.sort(key=lambda m: m["ts"])
            pick = lambda k: next((str(m[k]) for m in ms if m.get(k)), "")
            meta = {"id": f"import:{tool}:{sid}", "tool": tool, "source": "import", "title": redact(pick("title"))[:120],
                    "project": redact(pick("project")), "cwd": "", "errors": 0, "summary_only": False, "tokens": None, "used": None,
                    "model": pick("model"), "fallback_time": ms[0]["ts"], "sig": {}}
            yield build(meta, [(m["role"], m["ts"], str(m["text"]), False, 0) for m in ms], since, until, seen)


def drop_twins(rows):
    """Cursor 的命令行记录和 IDE 数据库可能存了同一个会话，留消息多的那份。"""
    best = {}
    for r in rows:
        key = ("cursor", r["id"].split(":")[-1]) if r["source"].startswith("cursor") else r["id"]
        if key not in best or len(r["prompts"]) > len(best[key]["prompts"]):
            best[key] = r
    return list(best.values())


def sync(since, until, tz):
    inv = inventory(since, until)
    agentsview("sync")
    seen = set()
    rows = [r for source in (from_archive, from_imports) for r in source(since, until, seen) if r]
    rows = sorted(drop_twins(rows), key=lambda r: r["start"])
    run = f"run-{local(since):%Y%m%d}-{local(until - 1):%Y%m%d}"
    (WORK / run).mkdir(exist_ok=True)
    write_jsonl(WORK / run / "sessions.jsonl", rows)
    got = Counter(r["source"] for r in rows)
    for s in inv["sources"]:
        s["sessions"] = got.get(s["key"], 0)
    save_json(WORK / run / "sources.json", inv)
    save_json(WORK / "current.json", {"run": run, "since": f"{local(since):%Y-%m-%d}", "until": f"{local(until - 1):%Y-%m-%d}", "tz": tz,
                                      "collected": f"{datetime.now():%Y-%m-%d %H:%M}"})
    print(f"\n归一化会话 {len(rows)} 个 -> {WORK / run / 'sessions.jsonl'}")
    for tool, n in Counter(r["tool"] for r in rows).most_common():
        print(f"  {tool}: {n}")
    silent = [s["tool"] for s in inv["sources"] if s["in_range"] and not s["sessions"]]
    if silent:
        print("注意，范围内有文件但一个会话都没读出来：" + "、".join(silent) + "（报告附录会列出）")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("inventory", "sync"):
        p = sub.add_parser(name)
        p.add_argument("--since", help="起始日，默认当年 1 月 1 日")
        p.add_argument("--until", help="结束日（含），默认今天")
        p.add_argument("--tz", help="时区，默认系统时区")
    p = sub.add_parser("import")
    p.add_argument("--type", required=True, choices=["chatgpt", "claude-ai", "gemini-apps"])
    p.add_argument("file")
    a = ap.parse_args()
    if a.cmd == "import":
        agentsview("import", "--type", a.type, str(Path(a.file).expanduser().resolve()))
        return
    set_tz(a.tz)
    today = datetime.now()
    since = day_start(a.since or f"{today:%Y}-01-01")
    until = (datetime.strptime(a.until or f"{today:%Y-%m-%d}", "%Y-%m-%d") + timedelta(days=1)).timestamp()
    if since >= until:
        die("起始日晚于结束日")
    work_dir()
    (WORK / "imports").mkdir(exist_ok=True)
    if a.cmd == "inventory":
        print_inventory(inventory(since, until), since, until)
    else:
        try:
            sync(since, until, a.tz)
        except ValueError as e:
            die(str(e))


if __name__ == "__main__":
    main()
