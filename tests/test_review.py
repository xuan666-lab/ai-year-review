"""合成数据测试：python3 -m unittest discover -s tests"""
import json, os, sqlite3, sys, tempfile, unittest
from pathlib import Path

HOME = tempfile.TemporaryDirectory()
os.environ["AI_YEAR_REVIEW_HOME"] = HOME.name
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import analyze, collect, common, render, turns

common.set_tz("Asia/Shanghai")
T0 = common.day_start("2026-03-02")
SINCE, UNTIL = common.day_start("2026-01-01"), common.day_start("2027-01-01")


def make(i=1, prompts=("给导出功能加上日期筛选",), last="好了", **over):
    meta = {"id": f"x:{i}", "tool": "Codex", "source": "codex", "title": "", "project": "p", "cwd": "", "errors": 0,
            "summary_only": False, "tokens": None, "model": "", "sig": {}, "fallback_time": T0, **over}
    msgs = []
    for k, p in enumerate(prompts):
        msgs += [("user", T0 + i * 7200 + k * 300, p, 0, 0), ("assistant", T0 + i * 7200 + k * 300 + 120, last, 0, 2)]
    return collect.build(meta, msgs, SINCE, UNTIL, set())


class Redact(unittest.TestCase):
    def test_secrets_removed(self):
        cases = {
            "用 sk-abcDEF1234567890abcd 调": "sk-abc", "export OPENAI_API_KEY=abcd1234efgh": "abcd1234", "密码是 hunter22": "hunter22",
            'password: "p@ssw0rd!"': "p@ssw0rd", "postgres://root:s3cret@db.host/x": "s3cret", "https://a.com/cb?token=zzz999&x=1": "zzz999",
            "Authorization: Bearer abc.def-123456": "abc.def", "打 13812345678 给我": "13812345678", "+86 138-1234-5678": "1234-5678",
            "发到 me.name+x@mail.example.com": "me.name", "身份证 11010519491231002X": "19491231", "ghp_abcdefghijklmnop1234": "ghp_abc",
            "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----": "MIIabc", "AKIAIOSFODNN7EXAMPLE": "AKIAIO",
            "eyJhbGciOiJIUzI1.eyJzdWIiOiIxMjM0.abc": "eyJhbG", "/Users/somebody/work/a.py": "somebody"}
        for text, secret in cases.items():
            self.assertNotIn(secret, common.redact(text), text)

    def test_passwords_without_label(self):
        secret = "Zebra2024889!"
        for text in ("203.0.113.9 root {} 再试试", "203.0.113.9:22 root {}看下能否连上", "203.0.113.9\nroot\n{}\n部署到这里", "服务器203.0.113.9 ubuntu {} 部署后端",
                     "db.example.com:22 admin/{}", "ssh root@203.0.113.9 -p 2222 {}", "ssh -p 22 root@203.0.113.9 ubuntu {} 部署", "http://203.0.113.9:8000/login demo_owner {}", "账号 `demo_owner` / `{}`。",
                     "(creds: `demo_owner` / `{}`)", "登录 demouser {}", "admin / {}", "| 账号 | 密码 |\n|---|---|\n| admin | {} |", "**密码**：{}", "密码 {}", "password `{}`"):
            got = common.redact(text.format(secret))
            self.assertNotIn("Zebra", got, text)
            self.assertIn("[密钥]", got, text)
            self.assertEqual(common.redact(got), got)
        for text, secret in {"203.0.113.9 root 88886666": "88886666", "203.0.113.9 root hunter22": "hunter22", "账号 demo / demo1234": "demo1234", "密码 abc123": "abc123",
                             "Kx*Qm^vT7RbnaW@PzL4C https://example.com/a": "Kx*Qm"}.items():
            self.assertNotIn(secret, common.redact(text), text)

    def test_ordinary_text_kept(self):
        for text in ("时间戳 1700000000000 没问题", "提交 9f8e7d6c5b4a39281706f5e4d3c2b1a098765432", "会话 12345678-90ab-4cde-8f01-234567890abc",
                     "src/components/UserProfileCardContainer2.tsx 报错", "token 用量太高了", "GPT-5 和 Claude 比一下",
                     "https://example.com/docs using React18! 和 Node22", "from 203.0.113.9 port 51234 ssh2", "ssh root@example 之后跑 docker compose up", "203.0.113.9 root 登录不上",
                     "换成 **Qwen3Max** 和 `UserCard.tsx#L120`", "密码 sha256 加盐", "登录 admin 后台看 dashboard", "chown root /data/app2", "账号密码不变，共 3 个账号",
                     "/root/abc1234/run.sh 里的 root | sort", "登录 页面改成 React18 写", "| 0.94 / 1.26 / *0.98a** |", "schema.json` with `Abc2024", "https://example.com/a where BASE=/opt/App-2024/x"):
            self.assertEqual(common.redact(text), text)

    def test_idempotent(self):
        once = common.redact("api_key=abcdef123456 13812345678")
        self.assertEqual(common.redact(once), once)


class CleanPrompt(unittest.TestCase):
    def test_wrappers(self):
        self.assertEqual(common.clean_prompt("<system-reminder data-role='x'>环境</system-reminder><user_query>画张图</user_query>"), "画张图")
        self.assertEqual(common.clean_prompt("还没好吗\n<system-reminder>\n内部\n</system-reminder>"), "还没好吗")
        self.assertEqual(common.clean_prompt("<command-name>/review</command-name><command-args>PR 12</command-args>"), "/review PR 12")
        for noise in ("/clear", "<command-name>/model</command-name>", "This session is being continued from a previous conversation", "[Request interrupted by user]"):
            self.assertEqual(common.clean_prompt(noise), "", noise)


    def test_thinking_removed_from_reply(self):
        self.assertEqual(common.clean_reply("[Thinking] 想一想 [/Thinking] 做完了"), "做完了")
        self.assertEqual(common.clean_reply("被截断的思考 [/Thinking] 好 [Thinking] 又想 [/Thinking]"), "好")


class Normalize(unittest.TestCase):
    def test_turns_and_time(self):
        s = make(prompts=("做一个页面", "不对，重来"))
        self.assertEqual((len(s["prompts"]), s["tools"], s["runs"]), (2, 4, [120, 120]))
        self.assertEqual(s["active"], 420)

    def test_long_gap_is_capped(self):
        self.assertEqual(collect.activity([0, 60, 60 + 86400]), 60 + collect.GAP)

    def test_replayed_prompt_counts_once(self):
        seen, meta = set(), lambda i: {"id": i, "fallback_time": T0, "sig": {}}
        msgs = [("user", T0, "同一句话", 0, 0)]
        self.assertEqual(len(collect.build(meta("a"), msgs, SINCE, UNTIL, seen)["prompts"]), 1)
        copy = collect.build(meta("b"), msgs, SINCE, UNTIL, seen)
        self.assertEqual((copy["prompts"], copy["copied"]), ([], True))

    def test_tokens_counted_once(self):
        row = lambda mid, ts, out: {"timestamp": ts, "claude_message_id": mid, "token_usage": out and json.dumps({"input_tokens": 1, "cache_read_input_tokens": 100, "output_tokens": out})}
        seen, rows = set(), [row("", "2026-03-02T10:00:00Z", None), row("m1", "2026-03-02T10:01:00Z", 9), row("", "2026-03-02T10:02:00Z", 19), row("m0", "2025-03-02T10:00:00Z", 9)]
        self.assertEqual(collect.tokens_used(rows, SINCE, UNTIL, seen), 110 + 120)
        self.assertEqual(collect.tokens_used(rows, SINCE, UNTIL, seen), 0)   # 续接时整段抄写
        self.assertIsNone(collect.tokens_used(rows[:1], SINCE, UNTIL, seen))

    def test_range(self):
        old = [("user", SINCE - 100, "去年的", 0, 0), ("user", SINCE + 100, "今年的", 0, 0)]
        s = collect.build({"id": "a", "fallback_time": None, "sig": {}}, old, SINCE, UNTIL, set())
        self.assertEqual([p["text"] for p in s["prompts"]], ["今年的"])
        self.assertIsNone(collect.build({"id": "a", "fallback_time": None, "sig": {}}, old[:1], SINCE, UNTIL, set()))

    def test_postponed_sessions_do_not_fail_sync(self):
        retry = "sync: session needs retry: codex:a (/x): could not read the Codex session it was forked from (b)\nsync: 2 sessions need retry: codex:a (/x)\n"
        done = "file sync: 9 files (8 synced, 1 skipped, {} failed) in 9ms\n"
        self.assertEqual(collect.postponed(retry + done.format(0)), 2)
        self.assertEqual(collect.postponed(retry.replace("2 sessions need", "1 session needs") + done.format(0) + "sync operation: canceled=false errors=0 deferred=1"), 1)
        for log in (retry + done.format(1), done.format(0), retry, retry + done.format(0) + "sync operation: errors=3 deferred=1", ""):
            self.assertEqual(collect.postponed(log), 0, log)

    def test_schema_mismatch_is_reported(self):
        folder = Path(HOME.name) / "agentsview"
        folder.mkdir(exist_ok=True)
        db = sqlite3.connect(folder / "sessions.db")
        db.execute("create table if not exists sessions(id)")
        db.close()
        with self.assertRaisesRegex(SystemExit, "表结构变了"):
            collect.open_archive()


class Requests(unittest.TestCase):
    """从发出请求到做完：时刻都用相对秒数。"""

    def took(self, *events):
        return [(round(r["took"]), round(r["work"]), r["ok"]) for r in self.chain([(T0 + t, k, x) for t, k, x in events])]

    def chain(self, events):
        return turns.chain(turns.cut_turns(events), events)

    def test_background_work_is_included(self):
        self.assertEqual(self.took((0, "H", "渲染"), (60, "a", None), (100, "E", None), (30000, "W", T0 + 50), (30050, "a", None), (30100, "E", None)), [(30100, 200, True)])

    def test_unrelated_wakeups_end_the_request(self):
        ask = ((0, "H", "改标题"), (60, "a", None), (100, "E", None))
        self.assertEqual(self.took(*ask, (30000, "w", None), (30100, "E", None)), [(100, 100, True)])      # 隔太久，来历不明
        self.assertEqual(self.took(*ask, (30000, "W", T0 - 500), (30100, "E", None)), [(100, 100, True)])  # 是更早的任务留下的
        self.assertEqual(self.took(*ask, (90000, "W", T0 + 50), (90100, "E", None)), [(100, 100, True)])   # 常驻服务第二天才退出
        self.assertEqual(self.took(*ask, (200, "Q", None), (300, "E", None)), [(100, 100, True)])

    def test_work_belongs_to_the_request_that_started_it(self):
        ask = ((0, "H", "跑评测"), (100, "E", None), (1000, "H", "顺便改个标题"), (1100, "E", None))
        self.assertEqual(self.took(*ask, (90000, "M", T0 + 50), (90100, "E", None)), [(90100, 200, True), (100, 100, True)])   # worker 隔多久来信都算

    def test_continue_joins_the_request(self):
        ask = ((0, "H", "执行计划"), (100, "E", None))
        self.assertEqual(self.took(*ask, (5000, "H", "继续"), (5300, "E", None)), [(5300, 400, True)])       # 中间在等你说话
        self.assertEqual(self.took((0, "H", "执行计划"), (100, "X", None), (5000, "H", "继续"), (5300, "E", None)), [(5300, 400, True)])
        self.assertEqual(self.took(*ask, (200, "H", "暂停下"), (210, "E", None), (5000, "H", "继续执行"), (5300, "E", None)), [(5300, 410, True)])
        self.assertEqual(self.took(*ask, (5000, "H", "好像不对"), (5300, "E", None)), [(100, 100, True), (300, 300, True)])
        self.assertEqual(self.took(*ask, (30000, "G", None), (30100, "E", None)), [(30100, 200, True)])      # 目标暂停后由你恢复
        self.assertEqual(self.took((0, "H", "执行计划"), (100, "a", None), (18000, "C", None), (18100, "E", None)), [(18100, 200, True)])   # 等额度恢复是实际耗时

    def test_waiting_for_the_user_is_elapsed_but_not_work(self):
        self.assertEqual(self.took((0, "H", "做页面"), (100, "a", None), (5100, "a", 5000), (5200, "E", None)), [(5200, 200, True)])
        self.assertEqual(self.took((0, "H", "做页面"), (100, "a", None), (40100, "a", None), (40200, "E", None)), [(40200, 200, True)])   # 休眠

    def test_progress_question_keeps_the_request_open(self):
        events = ((0, "H", "渲染全部镜头"), (50, "a", None), (100, "E", None), (1000, "H", "进度如何"), (1010, "a", None), (1020, "E", None))
        self.assertEqual(self.took(*events), [(100, 100, True)])          # 干完后问一句，不算还在做
        self.assertEqual(self.took(*events[:3], (1000, "H", "进度如何"), (1010, "a", None), (2000, "E", None)), [(2000, 1100, True)])
        self.assertEqual(self.took(*events, (3000, "W", T0 + 40), (3100, "E", None)), [(3100, 220, True)])

    def test_interrupted_and_steered(self):
        self.assertEqual(self.took((0, "H", "甲"), (10, "a", None), (20, "X", None), (100, "H", "乙"), (110, "a", None), (120, "H", "补一句"), (130, "a", None), (200, "E", None)),
                         [(20, 20, False), (100, 100, True)])

    def test_checked_span_overrides_the_rules(self):
        at = lambda m: f"2026-03-02T00:{m:02d}:00.000Z"
        turn = lambda m: [{"timestamp": at(m), "type": "user", "origin": {"kind": "human"}, "message": {"content": f"第 {m} 句"}},
                          {"timestamp": at(m + 1), "type": "assistant", "message": {"content": [], "stop_reason": "end_turn"}}]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "s.jsonl"
            path.write_text("\n".join(json.dumps(x, separators=(",", ":"), ensure_ascii=False) for m in (0, 10, 20, 30) for x in turn(m)))
            got = turns.measure(("claude", str(path), {}, {"from": at(10), "to": at(21), "goal": "整件事"}))
        self.assertEqual([(round(r["took"]), r.get("goal")) for r in got], [(660, "整件事"), (60, None), (60, None)])

    def test_raw_records(self):
        at = lambda s: f"2026-03-02T00:00:{s:02d}.000Z"
        t = lambda s: round(common.epoch(at(s)))
        line = lambda **d: json.dumps(d, separators=(",", ":")).encode()
        log = [line(type="user", timestamp=at(0), origin={"kind": "human"}, message={"content": "渲染"}),
               line(type="assistant", timestamp=at(5), message={"content": [{"type": "tool_use", "id": "toolu_1", "name": "Bash"}], "stop_reason": "tool_use"}),
               line(type="user", timestamp=at(6), message={"content": [{"type": "tool_result", "tool_use_id": "toolu_1"}]}),
               line(type="system", subtype="turn_duration", timestamp=at(9)),
               line(type="user", timestamp=at(30), origin={"kind": "task-notification"}, message={"content": "<task-notification><tool-use-id>toolu_1</tool-use-id><status>completed</status>"}),
               line(type="assistant", timestamp=at(39), message={"content": [], "stop_reason": "end_turn"})]
        self.assertEqual([(r["took"], r["work"]) for r in self.chain(turns.claude_events(log, {t(0): "渲染"}))], [(39, 18)])
        log = [line(timestamp=at(0), type="event_msg", payload={"type": "task_started"}),
               line(timestamp=at(1), type="response_item", payload={"type": "message", "role": "developer"}),
               line(timestamp=at(2), type="response_item", payload={"type": "message", "role": "user"}),
               line(timestamp=at(8), type="response_item", payload={"type": "function_call"}),
               line(timestamp=at(9), type="event_msg", payload={"type": "task_complete"})]
        self.assertEqual([(r["took"], r["ok"]) for r in self.chain(turns.codex_events(log, {t(2): "修一下"}))], [(7, True)])


class Origin(unittest.TestCase):
    settings = {"automated_projects": ["bot"], "automated_prompts": ["^每日巡检"]}

    def kind(self, s, rows=None):
        return analyze.classify_origin(s, analyze.machine_templates(rows or [s]), self.settings)[0]

    def test_signals(self):
        self.assertEqual(self.kind(make()), "owner")
        self.assertEqual(self.kind(make(sig={"rel": "subagent"})), "subagent")
        for sig in ({"rel": "subagent", "inferred": 1}, {"entry": "sdk-cli"}, {"kind": "non-interactive"}, {"sdk": True}, {"auto": 1}):
            self.assertEqual(self.kind(make(sig=sig)), "automated", sig)
        self.assertEqual(self.kind(make(sig={"rel": "continuation"})), "owner")
        self.assertEqual(self.kind(make(prompts=("/clear",))), "empty")

    def test_content_rules(self):
        for p in ("[cron:abc 每日简报] 请执行", '{"task":"群聊"}', "每日巡检：全部服务", "Reply with exactly OK"):
            self.assertEqual(self.kind(make(prompts=(p,))), "automated", p)
        self.assertEqual(self.kind(make(project="bot")), "automated")
        self.assertEqual(self.kind(make(cwd="/private/tmp/eval-3")), "automated")
        self.assertEqual(self.kind(make(cwd="/private/tmp/eval-3", prompts=("看看", "不对"))), "owner")

    def test_templates(self):
        text = "请按照下面的评分标准检查这份回答是否满足全部要求并给出最终分数，不要解释原因，也不要复述题目内容，编号 {}"
        single = [make(i, (text.format(i),)) for i in range(12)]
        self.assertEqual(self.kind(single[0], single), "automated")
        chatty = [make(i, (text.format(i), "不对，再看看")) for i in range(12)]
        self.assertEqual(self.kind(chatty[0], chatty), "owner")
        short = [make(i, ("继续",)) for i in range(30)]
        self.assertEqual(self.kind(short[0], short), "owner")


class Imports(unittest.TestCase):
    good = {"tool": "豆包工作", "session": "a", "time": "2026-09-03T14:20:00+08:00", "role": "user", "text": "列十个选题"}

    def parse(self, *rows):
        path = Path(HOME.name) / "in.jsonl"
        path.write_text("\n".join(r if isinstance(r, str) else json.dumps(r, ensure_ascii=False) for r in rows), "utf-8")
        return collect.parse_import(path)

    def test_good(self):
        groups = self.parse(self.good, "", {**self.good, "role": "assistant", "text": "好"}, {**self.good, "session": "b", "time": "2026-09-03 08:00"})
        self.assertEqual({k: len(v) for k, v in groups.items()}, {("豆包工作", "a"): 2, ("豆包工作", "b"): 1})

    def test_bad_lines_are_located(self):
        for row, message in (("{oops", "第 2 行不是合法 JSON"), ({**self.good, "role": "system"}, "第 2 行的 role"), ({**self.good, "time": "昨天"}, "第 2 行的 time"),
                             ({**self.good, "text": " "}, "第 2 行缺少字段：text"), ("[1]", "第 2 行缺少字段")):
            with self.assertRaisesRegex(ValueError, message):
                self.parse(self.good, row)


class Game(unittest.TestCase):
    def test_voyage(self):
        for tokens, reached in ((100, "还没跑完一场马拉松"), (5e4, "够跑一场马拉松"), (4.1e7, "够绕地球一圈"), (3.844e8, "已经飞过月球"), (6e12, "已经飞过冥王星"), (9e13, "已经飞过一光天")):
            self.assertEqual(analyze.voyage(tokens)["reached"], reached)

    def test_every_position_can_be_drawn(self):
        report = object.__new__(render.Report)
        report.values = {"tokens.all": {"text": "若干"}}
        for tokens in (1, *(d for _, d in analyze.STOPS), 9e13):
            report.charts = {"voyage": analyze.voyage(tokens), "badges": analyze.badges([], [7200], 0)}
            page = report.game()
            self.assertIn("8 枚徽章，点亮了 1 枚", page)
            self.assertLessEqual(float(page.split("--x:")[1].split("%")[0]), 100)
            self.assertNotIn("差 -", page)
        report.charts = {"badges": analyze.badges([], [], 0)}
        self.assertEqual(report.game(), "")   # 没有 token 记录、一枚都没亮，整节不出现

    def test_badges(self):
        day = lambda d, h=10: common.day_start(d) + h * 3600
        said = [(day("2026-02-27"), "继续"), (day("2026-02-28"), "继续吧。"), (day("2026-03-01", 3), "继续优化登录页"), (day("2026-03-05"), "谢谢，辛苦了"), (None, "你好")]
        got = {b["key"]: b for b in analyze.badges([{"t": t, "n": len(x), "text": x} for t, x in said], [7200], 3)}
        self.assertIn("连续 3 天", got["streak"]["text"])
        self.assertIn("“继续” 2 次", got["nudge"]["text"])
        self.assertIn("道谢 1 次", got["thanks"]["text"])
        self.assertIn("发出 1 条", got["night"]["text"])
        self.assertEqual((got["run"]["tier"], got["run"]["next"], got["thanks"]["next"]), (2, "到 8 小时升金牌", "到 10 次点亮"))
        self.assertEqual((got["thanks"]["left"], got["run"]["left"], got["night"]["levels"]), ("还差 9 次点亮", "还差 6 小时升金牌", ["50 条", "500 条", "2,000 条"]))
        self.assertAlmostEqual(got["run"]["along"], 2 / 3)   # 刚到银牌，走完三级里的两级
        self.assertEqual(len(analyze.badges([], [], 0)), 8)


class Pipeline(unittest.TestCase):
    """归类完整性、指标和报告校验。"""

    @classmethod
    def setUpClass(cls):
        cls.run_dir = Path(HOME.name) / "run"
        cls.run_dir.mkdir(exist_ok=True)
        common.save_json(Path(HOME.name) / "current.json", {"run": "run", "since": "2026-03-01", "until": "2026-03-31", "tz": "Asia/Shanghai"})
        cls.rows = [make(i, (f"给模块 {i} 加上导出", "不对，我说的是导入")) for i in range(30)] + [make(99, ("巡检",) * 20, sig={"auto": 1})]
        common.write_jsonl(cls.run_dir / "sessions.jsonl", cls.rows)

    def setUp(self):
        (Path(HOME.name) / "labels.jsonl").unlink(missing_ok=True)
        for f in (self.run_dir / "batches").glob("*") if (self.run_dir / "batches").exists() else []:
            f.unlink()

    def label(self, s, **over):
        return {"id": s["sid"], "goal": "加导出", "type": "写代码", "outcome": "完成", "friction": ["理解错需求"], "quote": "我说的是导入", "artifact": "", "asks": ["先确认再动手"], **over}

    def answer(self, items):
        (self.run_dir / "batches" / "b001.json").write_text(json.dumps(items, ensure_ascii=False), "utf-8")

    def test_incomplete_labels_block_report(self):
        analyze.prepare()
        owners = self.rows[:30]
        self.answer([self.label(s) for s in owners[:28]] + [self.label(owners[28], quote="他没说过这句"), self.label(owners[29], type="摸鱼"), {"id": "s-nope"}])
        with self.assertRaises(SystemExit):
            analyze.merge()
        self.assertEqual(len(analyze.cached_labels()), 28)
        with self.assertRaisesRegex(SystemExit, "还有 2 个会话没归类"):
            analyze.metrics()
        analyze.prepare()  # 只重新生成缺的
        self.assertEqual((self.run_dir / "batches" / "b001.md").read_text("utf-8").count("### s-"), 2)
        self.answer([self.label(s) for s in owners[28:]])
        analyze.merge()
        self.assertEqual(len(analyze.cached_labels()), 30)

    def test_changed_session_is_relabelled(self):
        analyze.prepare()
        self.answer([self.label(s) for s in self.rows[:30]])
        analyze.merge()
        changed = [make(0, ("换了一个需求",))] + self.rows[1:30]
        todo, _ = analyze.pending(changed, analyze.cached_labels())
        self.assertEqual([s["sid"] for s in todo], [changed[0]["sid"]])

    def report(self, edit=lambda f: None):
        analyze.prepare()
        self.answer([self.label(s) for s in self.rows[:30]])
        analyze.merge()
        analyze.asks()
        common.save_json(self.run_dir / "themes.json", [{"name": "先确认", "members": ["a1"]}])
        analyze.metrics()
        sid, ev = self.rows[0]["sid"], {"evidence": [self.rows[0]["sid"]]}
        sec = {"title": "结论", "body": ["共 {{sessions.owner}} 个"], **ev}
        findings = {"headline": "总评", "numbers": [{"metric": "sessions.owner", "label": "个会话"}], "top3_title": "三件事",
                    "top3": [{"title": "发现", "body": ["{{done}} 做完，用的是 GPT-5，3 月 2 日开始"], "so_what": "所以呢：改", **ev}] * 3,
                    "focus": dict(sec), "tools": dict(sec), "collab": dict(sec), "friction": {**sec, "quotes": [{"session": sid, "text": "不对，我说的是导入"}]},
                    "results": {**sec, "timeline": [{"month": "2026-03", "text": "上线", **ev}]},
                    "changes": {"title": "改", "items": [{"title": "规则", "kind": "规则", "why": "说过 {{theme.1.count}} 次", "evidence": ["theme:1"], "text": "先问 3 个问题 <b>"}] * 3}}
        edit(findings)
        _, _, rows = analyze.load_sessions()
        owners, labels = analyze.complete_labels(rows)
        return render.build_html(common.load_json(self.run_dir / "metrics.json"), findings, owners, labels, {})

    def test_report(self):
        page = self.report()
        self.assertIn("共 30 个", page)
        self.assertIn("100% 做完，用的是 GPT-5", page)
        self.assertIn("说过 30 次", page)
        self.assertIn("<b data-count>100%</b>", page)
        self.assertIn("先问 3 个问题 &lt;b&gt;", page)
        self.assertNotIn("{{", page)
        self.assertNotRegex(page, r"%%\w+%%")
        self.assertNotRegex(page, r"(src|href)=\"https?://")

    def test_totals_include_machine_sessions(self):
        names = ("sessions.all", "hours.all", "sessions.owner", "hours", "prompts", "days.active")
        page = self.report(lambda f: f.update(numbers=[{"metric": n, "label": n} for n in names]))
        self.assertIn("<b>31</b><span>sessions.all", page)
        self.assertIn("<b>5 小时</b><span>hours.all", page)
        self.assertIn("<b>3 小时</b><span>hours<", page)

    def test_art_title_keeps_headline(self):
        page = self.report(lambda f: f.update(title_svg="<svg></svg>"))
        self.assertIn('<h1><svg></svg></h1><p class="lead">总评</p>', page)

    def test_longest_requests_listed_once_per_session(self):
        rows = [{"sid": self.rows[i % 12]["sid"], "start": T0, "end": T0 + 99000, "took": 90000 - i * 3600, "work": 60, **({"goal": "核对过的任务"} if i == 0 else {})} for i in range(24)]
        common.save_json(self.run_dir / "turns.json", {"requests": rows, "sessions": 12, "unfinished": 1})
        self.addCleanup((self.run_dir / "turns.json").unlink)
        page = self.report(lambda f: f["collab"].update(body=["最久 {{request.longest}}，{{request.over_hour}}"]))
        self.assertIn("最久的 10 件事", page)
        self.assertIn("最久 25.0 小时，24 次请求用了 1 小时以上", page)
        self.assertEqual(page.count('class="dur"'), 10)
        self.assertEqual(page.count(">核对过的任务</a>"), 1)
        self.assertLess(page.index("25.0 小时</td>"), page.index("16.0 小时</td>"))

    def test_report_rejects(self):
        def change(section, key, value):
            return lambda f: f[section].__setitem__(key, value)
        cases = [
            (change("focus", "body", ["大约 37% 的会话"]), "手写了数字“37%”"), (change("focus", "title", "翻了三倍"), "手写了数字“三倍”"),
            (change("tools", "body", ["{{tool.Nope.sessions}}"]), "不存在的指标 tool.Nope.sessions"), (change("collab", "evidence", []), "没有证据"),
            (change("collab", "evidence", ["s-deadbeef"]), "证据 s-deadbeef 不是"), (change("collab", "evidence", [self.rows[30]["sid"]]), "不是本人发起的会话"),
            (change("friction", "quotes", [{"session": self.rows[0]["sid"], "text": "编的一句话"}]), "找不到原文"), (change("changes", "items", []), "需要 3 到 5 条")]
        for edit, message in cases:
            with self.assertRaisesRegex(SystemExit, message):
                self.report(edit)

    def test_theme_members_checked(self):
        self.report()
        for themes, message in (([{"name": "x", "members": ["a9"]}], "不在 asks.json"), ([{"name": "x", "members": ["a1"]}, {"name": "y", "members": ["a1"]}], "同时归到")):
            common.save_json(self.run_dir / "themes.json", themes)
            with self.assertRaisesRegex(SystemExit, message):
                analyze.metrics()


if __name__ == "__main__":
    unittest.main()
