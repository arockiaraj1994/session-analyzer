#!/usr/bin/env python3
"""Tests for ingest.py — parses a synthetic ~/.claude/projects tree (no real data).

  python3 tests/test_ingest.py     # standalone, no deps
  pytest tests/                     # if pytest is installed
"""
import os, sys, json, tempfile, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import ingest  # noqa: E402


def _line(obj):
    return json.dumps(obj) + "\n"


def _make_tree(tmp):
    """One project, one main session: a human turn, an assistant turn that uses
    Skill(deep-research) + Agent + Bash(git commit && git push), a /clear
    command, an /effort stdout, then a second human turn."""
    proj = os.path.join(tmp, "-home-user-proj")
    os.makedirs(proj)
    path = os.path.join(proj, "sess-1.jsonl")
    rows = [
        {"type": "user", "uuid": "u1", "timestamp": "2026-06-24T10:00:00Z",
         "sessionId": "sess-1", "message": {"role": "user", "content": "Build the awesome UI header"}},
        {"type": "assistant", "uuid": "a1", "timestamp": "2026-06-24T10:00:05Z",
         "sessionId": "sess-1",
         "message": {"role": "assistant", "model": "claude-opus-4-8",
                     "id": "msg_01", "requestId": "req_1",
                     "content": [
                         {"type": "tool_use", "id": "t1", "name": "Skill", "input": {"skill": "deep-research"}},
                         {"type": "tool_use", "id": "t2", "name": "Agent", "input": {"subagent_type": "Explore"}},
                         {"type": "tool_use", "id": "t3", "name": "Bash",
                          "input": {"command": "git commit -m x && git push"}},
                     ],
                     "usage": {"input_tokens": 200000, "cache_creation_input_tokens": 0,
                               "cache_read_input_tokens": 50, "output_tokens": 500}}},
        # /clear slash command
        {"type": "user", "uuid": "u2", "timestamp": "2026-06-24T10:01:00Z", "sessionId": "sess-1",
         "message": {"role": "user", "content": "<command-name>/clear</command-name>\n<command-args></command-args>"}},
        # effort change recorded in stdout
        {"type": "user", "uuid": "u3", "timestamp": "2026-06-24T10:01:01Z", "sessionId": "sess-1",
         "message": {"role": "user", "content": "<local-command-stdout>Set model to Opus with xhigh effort</local-command-stdout>"}},
        # second human turn (should inherit effort=xhigh)
        {"type": "user", "uuid": "u4", "timestamp": "2026-06-24T10:02:00Z", "sessionId": "sess-1",
         "message": {"role": "user", "content": "Move it 2px to the left"}},
        {"type": "assistant", "uuid": "a2", "timestamp": "2026-06-24T10:02:05Z", "sessionId": "sess-1",
         "message": {"role": "assistant", "model": "claude-sonnet-4-6", "id": "msg_02", "requestId": "req_2",
                     "content": [{"type": "text", "text": "done"}],
                     "usage": {"input_tokens": 10, "cache_read_input_tokens": 90, "output_tokens": 20}}},
    ]
    with open(path, "w") as f:
        for r in rows:
            f.write(_line(r))
    return tmp


def _report(tmp):
    return ingest.build_report(tmp, None, None, None)


def test_totals():
    with tempfile.TemporaryDirectory() as tmp:
        r = _report(_make_tree(tmp))
        t = r["totals"]
        assert t["sessions"] == 1, t
        assert t["human_messages"] == 3, t                 # 2 prompts + the /clear command
        assert t["api_calls"] == 2, t
        assert t["input_tokens"] == 200000 + 50 + 10 + 90, t
        assert t["cache_read_tokens"] == 50 + 90, t
        assert t["output_tokens"] == 520, t
        assert t["cache_breaks_over_100k"] == 1, t          # first call: 200k uncached
        assert t["max_session_tokens"] == 200000 + 50 + 500 + 10 + 90 + 20, t


def test_skills_and_git():
    with tempfile.TemporaryDirectory() as tmp:
        r = _report(_make_tree(tmp))
        assert r["skills"].get("deep-research") == 1, r["skills"]
        assert r["skills"].get("clear") == 1, r["skills"]
        assert r["git_events"] == {"branch_creates": 0, "commits": 1, "pushes": 1}, r["git_events"]


def test_skill_namespace_normalized():
    with tempfile.TemporaryDirectory() as tmp:
        proj = os.path.join(tmp, "-p")
        os.makedirs(proj)
        with open(os.path.join(proj, "s.jsonl"), "w") as f:
            f.write(_line({"type": "assistant", "uuid": "x", "timestamp": "2026-06-24T10:00:00Z",
                           "sessionId": "s", "message": {"role": "assistant", "id": "msg_0a", "requestId": "r",
                           "content": [{"type": "tool_use", "id": "t", "name": "Skill",
                                        "input": {"skill": "frontend-design:frontend-design"}}],
                           "usage": {"input_tokens": 1, "output_tokens": 1}}}))
        r = ingest.build_report(tmp, None, None, None)
        assert r["skills"].get("frontend-design") == 1, r["skills"]


def test_turns_effort_and_fanout():
    with tempfile.TemporaryDirectory() as tmp:
        r = _report(_make_tree(tmp))
        turns = {t["prompt"]: t for t in r["turns"]}
        big = turns["Build the awesome UI header"]
        assert big["subagent_calls"] == 1, big       # one Agent launch
        assert big["api_calls"] == 1 and big["tokens"] == 200550, big
        assert big["model"] == "claude-opus-4-8", big
        second = turns["Move it 2px to the left"]
        assert second.get("effort") == "xhigh", second   # carried from the stdout
        # turns are sorted by tokens desc
        assert r["turns"][0]["tokens"] >= r["turns"][-1]["tokens"]


def test_uuid_dedupe():
    # a resumed session replays the same uuid; usage must not be double counted
    with tempfile.TemporaryDirectory() as tmp:
        proj = os.path.join(tmp, "-p")
        os.makedirs(proj)
        row = {"type": "assistant", "uuid": "dup", "timestamp": "2026-06-24T10:00:00Z",
               "sessionId": "s", "message": {"role": "assistant", "id": "msg_0z", "requestId": "rq",
               "content": [], "usage": {"input_tokens": 5, "output_tokens": 5}}}
        with open(os.path.join(proj, "s.jsonl"), "w") as f:
            f.write(_line(row)); f.write(_line(row))
        r = ingest.build_report(tmp, None, None, None)
        assert r["totals"]["api_calls"] == 1, r["totals"]


def test_since_filter():
    with tempfile.TemporaryDirectory() as tmp:
        _make_tree(tmp)
        # cutoff in the far future drops everything
        future = ingest.parse_since("0d") + 10 * 365 * 86_400_000
        r = ingest.build_report(tmp, future, "7d", None)
        assert r["totals"]["api_calls"] == 0 and r["turns"] == [], r["totals"]


def test_cli_emits_valid_json():
    with tempfile.TemporaryDirectory() as tmp:
        _make_tree(tmp)
        out = os.path.join(tmp, "sr.json")
        res = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "ingest.py"),
                              "--dir", tmp, "--since", "3650d", "-o", out],
                             capture_output=True, text=True)
        assert res.returncode == 0, res.stderr
        rep = json.load(open(out))
        assert set(rep) >= {"meta", "totals", "skills", "git_events", "sessions", "cache_breaks", "turns"}
        # generated report must be gradable by analyze.py
        res2 = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "analyze.py"),
                               out, "-o", tmp, "--no-pdf", "--now", "2026-06-24T00:00:00+00:00"],
                              capture_output=True, text=True)
        assert res2.returncode == 0, res2.stderr
        assert "overall=" in res2.stdout


def _run():
    tests = [v for k, v in sorted(globals().items())
             if k.startswith("test_") and callable(v)]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"ERROR {t.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(_run())
