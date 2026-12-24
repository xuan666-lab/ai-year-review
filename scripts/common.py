"""脱敏、文本清洗、时间与工作目录。三个脚本共用，只依赖标准库。"""
import json, os, re, sys, time
from datetime import datetime
from pathlib import Path

WORK = Path(os.environ.get("AI_YEAR_REVIEW_HOME") or Path.home() / ".ai-year-review")

_SECRET_NAME = r"(?:[\w-]*(?:api[_-]?key|apikey|secret|token|passwd|password|pwd|access[_-]?key|private[_-]?key)|密码|口令|密钥|令牌)"
# 没写“密码”两个字的口令：靠前面的服务器地址、登录名或账号来认。只认 ASCII，遇到中文就停
_LOGIN = r"(?i:root|ubuntu|admin|administrator|debian|centos|ec2-user|opc|deploy)(?![A-Za-z0-9_])"
_NAME = r"[A-Za-z0-9_][A-Za-z0-9_.@-]{1,40}"
_HOST = r"(?<![A-Za-z0-9_.@-])[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)+(?::\d+)?(?:/[^\s`\"'|\u0080-\U0010ffff]*)?"
_ADDR = r"(?:https?://[^\s`\"'|\u0080-\U0010ffff]+|(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?(?![\d.]))"
_GAP = r"(?:[\s`\"'*|]+(?:/[\s`\"'*]+)?)"
_CHAR = r"[^\s`\"'|\u0080-\U0010ffff]"
_PASS = rf"(?![/~.\[-])(?={_CHAR}*[\d!@#$%^&*]){_CHAR}{{6,}}"          # 前文已经很明确，带数字或符号就算
_MIXED = rf"(?![/~.\[-])(?!(?i:sha|md|base|aes|argon)-?\d)(?={_CHAR}*[A-Za-z])(?={_CHAR}*\d){_CHAR}{{6,}}"
# 前文不够明确时要更像口令：大小写加四位连续数字，或字母、数字中间夹着符号
_STRONG = (rf"(?![/~.\[-])(?:(?={_CHAR}*[a-z])(?={_CHAR}*[A-Z])(?={_CHAR}*\d{{4}})|(?={_CHAR}*[A-Za-z])(?={_CHAR}*\d)(?={_CHAR}*[!$^&*][A-Za-z0-9]))"
           rf"(?!{_CHAR}*[/(=]){_CHAR}{{6,}}")
_TOKEN = r"[A-Za-z0-9!@#$^&*_.~+-]"
_RULES = [
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", "[私钥]"),
    (r"(\b[a-z][a-z0-9+.-]*://)[^\s/@:]*:[^\s/@]+@", r"\1[凭据]@"),
    (r"(?i)([?&#][\w-]*(?:token|key|secret|sig|signature|password|pwd|auth|code|ticket|session)=)[^&\s\"'<>]+", r"\1[凭据]"),
    (r"\beyJ[\w-]{8,}\.[\w-]{8,}(?:\.[\w-]*)?", "[token]"),
    (r"\b(?:sk|pk|rk|ak|tvly|fc|hf|gsk|xai|npm|glpat|dop_v1|ghp|gho|ghu|ghs|github_pat|xox[abposr]|lin_api)[-_][\w-]{12,}", "[密钥]"),
    (r"\b(?:AKIA|ASIA|LTAI|AKID)[A-Za-z0-9]{12,}\b", "[密钥]"),
    (r"\bAIza[\w-]{30,}", "[密钥]"),
    (r"(?i)\b(bearer|basic)\s+[\w.~+/=-]{8,}", r"\1 [token]"),
    (r"(?i)(" + _SECRET_NAME + r"[\"'`*]*\s*(?:[:=：]|是|为)\s*[\"'`*]*)(?!\[)[^\s\"',，。;；]{4,}", r"\1[密钥]"),
    (rf"((?:密码|口令|(?<![A-Za-z])(?i:passwd|password|pwd)){_GAP}){_MIXED}", r"\1[密钥]"),
    (rf"({_HOST}{_GAP}{_LOGIN}(?:{_GAP}|\s*[/:：,，]\s*)){_PASS}", r"\1[密钥]"),
    (rf"({_ADDR}{_GAP}{_NAME}{_GAP}){_STRONG}", r"\1[密钥]"),
    (rf"((?<![A-Za-z0-9_]){_LOGIN}@[A-Za-z0-9_.-]+(?:\s+-p\s*\d+)?{_GAP}(?:{_LOGIN}{_GAP})?){_STRONG}", r"\1[密钥]"),
    (rf"((?<![A-Za-z0-9_/.-]){_LOGIN}[`\"']?(?:\s+/\s+|\s*\|\s*)[`\"']?){_PASS}", r"\1[密钥]"),
    (rf"((?:用户名?|账号|账户|登录|(?<![A-Za-z])(?i:user(?:name)?|login|creds))[\s:：=(`\"'*]*{_NAME}[`\"']?\s+/\s+[`\"']?){_MIXED}", r"\1[密钥]"),
    (rf"((?:用户名?|账号|账户|登录|(?<![A-Za-z])(?i:user(?:name)?|login|creds))[\s:：=(`\"'*]*{_NAME}{_GAP}){_STRONG}", r"\1[密钥]"),
    # 单独贴出来的口令：大小写、数字俱全，中间夹着两个以上符号
    (rf"(?<!{_TOKEN})(?<![/=:])(?=\S{{0,64}}[a-z])(?=\S{{0,64}}[A-Z])(?=\S{{0,64}}\d)(?={_TOKEN}{{0,64}}[A-Za-z0-9][!@#$^&*][A-Za-z0-9]{_TOKEN}{{0,64}}?(?<=[A-Za-z0-9])[!@#$^&*][A-Za-z0-9])"
     rf"{_TOKEN}{{10,64}}(?!{_TOKEN})(?![/=(\[{{<])", "[密钥]"),
    # 长随机串：同时含大小写和数字，路径和 UUID 不会命中
    (r"(?<![\w/-])(?=[\w-]*[a-z])(?=[\w-]*[A-Z])(?=[\w-]*\d)[A-Za-z0-9_-]{32,}(?![\w/-])", "[密钥]"),
    (r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "[邮箱]"),
    (r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:[0-2]\d|3[01])\d{3}[\dXx](?![\dA-Za-z])", "[身份证号]"),
    (r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d[- ]?\d{4}[- ]?\d{4}(?!\d)", "[手机号]"),
    (r"(/Users/|/home/|C:\\Users\\)[^/\\\s\"']+", "~"),
]
_RULES = [(re.compile(p, re.S), r) for p, r in _RULES]


def redact(text):
    for pattern, repl in _RULES:
        text = pattern.sub(repl, text)
    return text


# 各工具会把环境信息、提醒、附件说明拼进用户消息，这些不是人说的话
_TAGS = ("system-reminder|system-notification|environment_context|user_info|additional_data|user_instructions|"
         "mavis-attachments|attachments|local-command-stdout|local-command-stderr|local-command-caveat|"
         "bash-stdout|bash-stderr|bash-input|task-notification|ide_opened_file|ide_selection|image_local_path|INSTRUCTIONS|hook_context")
_BLOCK = re.compile(rf"<({_TAGS})\b[^>]*>.*?</\1>", re.S)
_COMMAND = re.compile(r"<command-name>\s*(\S+?)\s*</command-name>.*?(?:<command-args>(.*?)</command-args>|\Z)", re.S)
_NOT_HUMAN = re.compile(r"\s*(This session is being continued from a previous|\[Request interrupted|Caveat: The messages below|# AGENTS\.md instructions)")
# 只是操作界面的命令，不算交代任务
_UI_COMMAND = re.compile(r"/(clear|model|login|logout|exit|quit|compact|resume|config|help|cost|status|usage|limits|mcp|permissions|new|fast|effort|theme|doctor|context)\b[^\n]{0,40}$")


def clean_prompt(text):
    """取出人真正输入的话；不是人说的返回空串。"""
    queries = re.findall(r"<user_query>(.*?)</user_query>", text, re.S)
    if queries:
        text = "\n".join(queries)
    text = _BLOCK.sub("", text)
    text = _COMMAND.sub(lambda m: f"{m[1]} {m[2] or ''}", text).strip()
    if _NOT_HUMAN.match(text) or _UI_COMMAND.fullmatch(text):
        return ""
    return re.sub(r"[ \t\r]+", " ", re.sub(r"\n\s*\n+", "\n", text)).strip()


def clean_reply(text):
    """去掉思考过程；正文是从尾部截的，开头的标记可能已经不在。"""
    text = re.sub(r"\A(?:(?!\[Thinking\]).)*?\[/Thinking\]", "", text, flags=re.S)
    return re.sub(r"\[Thinking\].*?(?:\[/Thinking\]|\Z)", "", text, flags=re.S).strip()


def epoch(value):
    """ISO 时间、秒或毫秒 -> 秒。没有时区的按本机时区。解析不了返回 None。"""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return value / 1000 if value > 1e11 else float(value)
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def local(ts):
    return datetime.fromtimestamp(ts)


def day_start(text):
    return datetime.strptime(text, "%Y-%m-%d").timestamp()


def set_tz(name):
    if name:
        from zoneinfo import ZoneInfo
        ZoneInfo(name)  # 名字写错时立刻报错，不要悄悄退回 UTC
        os.environ["TZ"] = name
        time.tzset()


def load_json(path, default=None):
    try:
        return json.loads(Path(path).read_text("utf-8"))
    except FileNotFoundError:
        return default


def save_json(path, data):
    tmp = Path(f"{path}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    tmp.replace(path)


def read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_jsonl(path, rows):
    tmp = Path(f"{path}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    tmp.replace(path)


def work_dir():
    WORK.mkdir(parents=True, exist_ok=True)
    WORK.chmod(0o700)
    return WORK


def current_run():
    """(本次运行目录, 范围信息)；由 collect.py sync 写入。"""
    cur = load_json(WORK / "current.json")
    if not cur:
        die("还没有采集数据，先运行 collect.py sync")
    set_tz(cur.get("tz"))
    return WORK / cur["run"], cur


def die(message):
    sys.exit(f"错误：{message}")
