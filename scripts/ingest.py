#!/usr/bin/env python3
"""
session-analyzer/ingest.py — build the session-report *intermediate JSON* from
real Claude Code transcripts (~/.claude/projects/**/*.jsonl).

session-analyzer grades an intermediate JSON; it does not, on its own, capture
one. This script is the missing front half: it scans the same transcripts the
sibling `session-report` tool reads and emits exactly the schema `analyze.py`
consumes (see SCHEMA.md), so `/session-analyze` can grade live usage end-to-end.

Pure standard library (matches analyze.py — no third-party deps). The parsing
mirrors the proven logic of session-report's analyze-sessions.mjs (uuid/request
dedupe, human-turn detection, Skill/Agent/Bash tool scanning, >100k cache-break
detection, per-session token spans), reimplemented in Python and shaped to the
analyzer's schema.

Usage:
  python3 ingest.py [--dir ~/.claude/projects] [--since 7d] [--project SUBSTR] [-o out.json]

Notes / honest limitations:
  - Per-turn `effort` is best-effort: /effort and /model record an empty
    <command-args>; the chosen value only appears in ANSI-wrapped
    <local-command-stdout>. We parse that when present and carry it forward;
    otherwise `effort` is omitted for that turn.
  - Sub-agent *token* usage is rolled into session totals (so max_session_tokens
    matches reality) but NOT folded into the spawning turn's `tokens`
    (cross-file attribution is intentionally out of scope). `subagent_calls` per
    turn counts the `Agent` tool calls launched in that turn (the fan-out).
"""
import argparse, json, os, re, sys, datetime

ANSI = re.compile(r"\x1b\[[0-9;]*m")
SLASH = re.compile(r"<command-(?:name|message)>/?([^<]+)</command-")
EFFORT_WORD = r"(x-?high|extra-high|xhigh|high|medium|low)"
EFFORT_PATS = [
    re.compile(rf"with\s+{EFFORT_WORD}\s+effort", re.I),
    re.compile(rf"effort\s+to\s+{EFFORT_WORD}", re.I),
    re.compile(rf"\beffort[:=]\s*{EFFORT_WORD}", re.I),
]
CACHE_BREAK_THRESHOLD = 100_000
IDLE_GAP_MS = 5 * 60 * 1000  # informational only

GIT_BRANCH = re.compile(r"git\s+(?:checkout\s+-b|switch\s+-c|worktree\s+add)")
GIT_BRANCH_NAMED = re.compile(r"git\s+branch\s+(?!-)\S")
GIT_COMMIT = re.compile(r"git\s+commit")
GIT_PUSH = re.compile(r"git\s+push")


def parse_since(s):
    """'7d' / '24h' / ISO-8601 -> epoch ms (or None for no filter)."""
    if not s:
        return None
    m = re.fullmatch(r"(\d+)([dh])", s)
    if m:
        unit = 86_400_000 if m.group(2) == "d" else 3_600_000
        now_ms = datetime.datetime.now(datetime.timezone.utc).timestamp() * 1000
        return now_ms - int(m.group(1)) * unit
    try:
        return datetime.datetime.fromisoformat(s).timestamp() * 1000
    except ValueError:
        return None


def window_days(s):
    if not s:
        return 7
    m = re.fullmatch(r"(\d+)([dh])", s)
    if m:
        return int(m.group(1)) if m.group(2) == "d" else round(int(m.group(1)) / 24, 1)
    return "?"


def parse_ts(v):
    if not v:
        return None
    try:
        return datetime.datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp() * 1000
    except (ValueError, TypeError):
        return None


def walk(root):
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            if name.endswith(".jsonl"):
                yield os.path.join(dirpath, name)


def classify(path, root):
    """-> (project, session_id, kind) where kind is 'main' or 'subagent'."""
    rel = os.path.relpath(path, root)
    parts = rel.split(os.sep)
    project = parts[0] if parts else "?"
    if "subagents" in parts:
        i = parts.index("subagents")
        return project, parts[i - 1], "subagent"
    if "workflows" in parts:
        return project, (parts[1] if len(parts) > 1 else parts[-1]), "subagent"
    return project, os.path.basename(path)[:-len(".jsonl")], "main"


def preview(text, slash):
    if slash:
        return "/" + slash
    if not text:
        return "(non-text)"
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()
    return t[:237] + "…" if len(t) > 240 else t


def detect_effort(text):
    t = ANSI.sub("", text)
    for pat in EFFORT_PATS:
        m = pat.search(t)
        if m:
            return m.group(1).lower()
    return None


class Acc:
    """Mutable accumulators for the whole scan."""
    def __init__(self):
        self.sessions = set()
        self.human_messages = 0
        self.api_calls = 0
        self.in_uncached = 0
        self.in_cache_create = 0
        self.in_cache_read = 0
        self.output = 0
        self.cache_breaks = []          # [{uncached, total}]
        self.skills = {}                # name -> count
        self.git = {"branch_creates": 0, "commits": 0, "pushes": 0}
        self.prompts = {}               # pk -> turn dict
        self.session_turns = {}         # session -> [pk]
        self.spans = {}                 # session -> {first, last, tokens}
        self.seen_uuids = set()
        self.seen_requests = set()

    def bump_skill(self, name):
        self.skills[name] = self.skills.get(name, 0) + 1

    def span(self, sid, project):
        sp = self.spans.get(sid)
        if not sp:
            sp = {"first": None, "last": None, "tokens": 0, "project": project}
            self.spans[sid] = sp
        return sp


def process_file(path, project, sid, kind, since, acc):
    file_api = {}            # key -> {usage, prompt}
    current_prompt = None
    current_effort = None
    current_model = None
    first_ts = last_ts = None
    span = acc.span(sid, project)

    try:
        f = open(path, "r", encoding="utf-8", errors="ignore")
    except OSError:
        return
    with f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue

            uuid = e.get("uuid")
            if uuid:
                if uuid in acc.seen_uuids:
                    continue
                acc.seen_uuids.add(uuid)

            ts = parse_ts(e.get("timestamp"))
            if ts is not None:
                if since and ts < since:
                    continue
                if first_ts is None:
                    first_ts = ts
                last_ts = ts

            etype = e.get("type")
            msg = e.get("message") or {}

            if etype == "user":
                if e.get("isMeta") or e.get("isCompactSummary"):
                    continue
                content = msg.get("content")
                text, is_tool_result = None, False
                if isinstance(content, str):
                    text = content
                elif isinstance(content, list) and content:
                    first = content[0] or {}
                    if first.get("type") == "tool_result":
                        is_tool_result = True
                    elif first.get("type") == "text":
                        text = first.get("text") or ""
                if is_tool_result:
                    continue

                slash = None
                if text:
                    # parse effort from command stdout BEFORE skipping it, so the
                    # value carries forward to subsequent turns.
                    eff = detect_effort(text)
                    if eff:
                        current_effort = eff
                    # system-injected / non-human records: not new prompts.
                    if text.lstrip().startswith(
                        ("<task-notification", "<scheduled-wakeup", "<background-task",
                         "<local-command-stdout", "<local-command-stderr",
                         "[Request interrupted")):
                        continue
                    m = SLASH.search(text)
                    if m:
                        slash = m.group(1).strip()
                        acc.bump_skill(slash)

                if kind == "main" and not e.get("isSidechain"):
                    acc.human_messages += 1
                    pk = uuid or f"{sid}:{e.get('timestamp')}"
                    if pk not in acc.prompts:
                        acc.prompts[pk] = {
                            "prompt": preview(text, slash), "tokens": 0,
                            "api_calls": 0, "subagent_calls": 0,
                            "effort": current_effort, "model": current_model,
                        }
                    current_prompt = pk
                    acc.session_turns.setdefault(sid, []).append(pk)
                continue

            if etype == "assistant":
                model = msg.get("model")
                if model:
                    current_model = model
                    if current_prompt and acc.prompts[current_prompt].get("model") is None:
                        acc.prompts[current_prompt]["model"] = model
                for c in (msg.get("content") or []):
                    if not isinstance(c, dict) or c.get("type") != "tool_use":
                        continue
                    name = c.get("name")
                    cin = c.get("input") or {}
                    if name == "Skill" and cin.get("skill"):
                        sk = str(cin["skill"]).split(":")[-1]
                        acc.bump_skill(sk)
                    elif name in ("Agent", "Task"):
                        if current_prompt:
                            acc.prompts[current_prompt]["subagent_calls"] += 1
                    elif name == "Bash":
                        cmd = str(cin.get("command", ""))
                        acc.git["branch_creates"] += len(GIT_BRANCH.findall(cmd)) + len(GIT_BRANCH_NAMED.findall(cmd))
                        acc.git["commits"] += len(GIT_COMMIT.findall(cmd))
                        acc.git["pushes"] += len(GIT_PUSH.findall(cmd))

                usage = msg.get("usage")
                if not usage:
                    continue
                mid = msg.get("id")
                key = (e.get("requestId")
                       or (mid if isinstance(mid, str) and mid.startswith("msg_0") and len(mid) > 10 else None)
                       or f"{path}:{uuid or ''}")
                prev = file_api.get(key)
                if not prev or (usage.get("output_tokens") or 0) >= (prev["usage"].get("output_tokens") or 0):
                    file_api[key] = {"usage": usage, "prompt": current_prompt}
                continue

    # commit per-file api calls (global request dedupe)
    for key, val in file_api.items():
        if key in acc.seen_requests:
            continue
        acc.seen_requests.add(key)
        u = val["usage"]
        iu = u.get("input_tokens") or 0
        ic = u.get("cache_creation_input_tokens") or 0
        ir = u.get("cache_read_input_tokens") or 0
        ot = u.get("output_tokens") or 0
        tot = iu + ic + ir + ot

        acc.api_calls += 1
        acc.in_uncached += iu
        acc.in_cache_create += ic
        acc.in_cache_read += ir
        acc.output += ot
        span["tokens"] += tot

        pk = val["prompt"]
        if pk and kind == "main" and pk in acc.prompts:
            r = acc.prompts[pk]
            r["api_calls"] += 1
            r["tokens"] += tot

        uncached = iu + ic
        if uncached > CACHE_BREAK_THRESHOLD:
            acc.cache_breaks.append({"uncached": uncached, "total": uncached + ir})

    if first_ts is not None:
        acc.sessions.add(sid)
        if span["first"] is None or first_ts < span["first"]:
            span["first"] = first_ts
        if span["last"] is None or (last_ts or first_ts) > span["last"]:
            span["last"] = last_ts or first_ts


def build_report(root, since, since_raw, project_filter):
    acc = Acc()
    files = [(p,) + classify(p, root) for p in walk(root)]
    if project_filter:
        files = [t for t in files if project_filter in t[1]]
    # main files first so replayed uuids attribute to the parent, not a fork
    files.sort(key=lambda t: 0 if t[3] == "main" else 1)
    for path, project, sid, kind in files:
        process_file(path, project, sid, kind, since, acc)

    sessions = []
    max_session_tokens = 0
    for sid, sp in acc.spans.items():
        if sp["tokens"] <= 0:
            continue
        dur = 0.0
        if sp["first"] is not None and sp["last"] is not None:
            dur = round((sp["last"] - sp["first"]) / 60000, 1)
        sessions.append({"id": sid, "tokens": sp["tokens"], "duration_min": dur})
        max_session_tokens = max(max_session_tokens, sp["tokens"])
    sessions.sort(key=lambda s: s["tokens"], reverse=True)

    turns = []
    for r in acc.prompts.values():
        if r["api_calls"] <= 0:
            continue
        t = {"prompt": r["prompt"], "tokens": r["tokens"],
             "api_calls": r["api_calls"], "subagent_calls": r["subagent_calls"]}
        if r.get("effort"):
            t["effort"] = r["effort"]
        if r.get("model"):
            t["model"] = r["model"]
        turns.append(t)
    turns.sort(key=lambda t: t["tokens"], reverse=True)

    now = datetime.datetime.now(datetime.timezone.utc)
    return {
        "meta": {"window_days": window_days(since_raw),
                 "generated_at": now.isoformat(),
                 "tool": "session-analyzer/ingest.py"},
        "totals": {
            "sessions": len(acc.sessions),
            "human_messages": acc.human_messages,
            "api_calls": acc.api_calls,
            "input_tokens": acc.in_uncached + acc.in_cache_create + acc.in_cache_read,
            "cache_read_tokens": acc.in_cache_read,
            "output_tokens": acc.output,
            "cache_breaks_over_100k": len(acc.cache_breaks),
            "max_session_tokens": max_session_tokens,
        },
        "skills": acc.skills,
        "git_events": acc.git,
        "sessions": sessions,
        "cache_breaks": acc.cache_breaks,
        "turns": turns,
    }


def main():
    ap = argparse.ArgumentParser(description="Build the session-report intermediate JSON from ~/.claude/projects transcripts.")
    ap.add_argument("--dir", default=os.path.join(os.path.expanduser("~"), ".claude", "projects"),
                    help="transcripts root (default: ~/.claude/projects)")
    ap.add_argument("--since", default="7d", help="window: Nd / Nh / ISO-8601 (default: 7d)")
    ap.add_argument("--project", default=None, help="only include projects whose dir name contains this substring")
    ap.add_argument("-o", "--out", default=None, help="output path (default: stdout)")
    a = ap.parse_args()

    if not os.path.isdir(a.dir):
        sys.stderr.write(f"[ingest] transcripts dir not found: {a.dir}\n")
        sys.exit(1)

    report = build_report(a.dir, parse_since(a.since), a.since, a.project)
    text = json.dumps(report, indent=2)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        t = report["totals"]
        sys.stderr.write(f"[ingest] wrote {a.out}: {t['sessions']} sessions, "
                         f"{t['human_messages']} messages, {len(report['turns'])} turns, "
                         f"{t['input_tokens']/1e6:.0f}M input tokens.\n")
    else:
        sys.stdout.write(text + "\n")


if __name__ == "__main__":
    main()
