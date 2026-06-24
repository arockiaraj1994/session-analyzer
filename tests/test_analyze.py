#!/usr/bin/env python3
"""Regression tests for analyze.py.

Runnable two ways:
  python3 tests/test_analyze.py     # standalone, no deps
  pytest tests/                     # if pytest is installed

Each test pins one of the fixes from the code review so they can't regress.
"""
import os, sys, re, json, subprocess, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import analyze  # noqa: E402

NOW = datetime.datetime(2026, 6, 24, tzinfo=datetime.timezone.utc)
SAMPLE = os.path.join(ROOT, "examples", "sample-report.json")
RUBRIC = os.path.join(ROOT, "scripts", "rubric.json")


def _rub():
    return analyze.load_json(RUBRIC)


def _build():
    rep = analyze.load_json(SAMPLE)
    rub = _rub()
    m = analyze.compute_metrics(rep, rub)
    s, ev = analyze.score(m, rub)
    return rep, rub, m, s, ev


def test_all_scores_in_range():
    _, rub, _, s, _ = _build()
    for d in rub["dimensions"]:
        assert 1.0 <= s[d["id"]] <= 10.0, (d["id"], s[d["id"]])


def test_displayed_score_is_consistent():
    # F1 guard: each dimension's score is rounded ONCE and shown identically in
    # both the Scorecard (**N**) and the Findings table (N/10), == int(round(score)).
    rep, rub, m, s, ev = _build()
    md = analyze.render_markdown(analyze.build_report_model(rep, m, s, ev, rub, NOW))
    scorecard = dict(re.findall(r"^\| (.+?) \| \*\*(\d+)\*\* \|", md, re.M))
    findings = dict(re.findall(r"^\| (.+?) \| (\d+)/10 \|", md, re.M))
    assert len(scorecard) == len(rub["dimensions"]), scorecard
    assert len(findings) == len(rub["dimensions"]), findings
    for d in rub["dimensions"]:
        expected = str(int(round(s[d["id"]])))
        assert scorecard[d["label"]] == expected, (d["label"], scorecard[d["label"]], expected)
        assert findings[d["label"]] == expected, (d["label"], findings[d["label"]], expected)


def test_max_session_falls_back_to_totals():
    # F7: sessions present but without a tokens field must not zero out the metric.
    rep = {"totals": {"max_session_tokens": 71000000},
           "sessions": [{"id": "x", "duration_min": 30}]}
    m = analyze.compute_metrics(rep, _rub())
    assert m["max_session_tokens"] == 71000000


def test_empty_cache_breaks_list_is_zero():
    # F9: a clean session (empty list) must not inherit the stale totals tally.
    rep = {"totals": {"cache_breaks_over_100k": 5}, "cache_breaks": []}
    m = analyze.compute_metrics(rep, _rub())
    assert m["cache_breaks"] == 0


def test_cache_breaks_filters_below_100k():
    # F9: only breaks that crossed 100k are counted.
    rep = {"cache_breaks": [{"total": 120000}, {"total": 50000}, {"uncached": 101000}]}
    m = analyze.compute_metrics(rep, _rub())
    assert m["cache_breaks"] == 2


def test_prompt_clarity_bounded_for_non_ui_vague():
    # F8: vague non-UI prompts must not push the ratio above 1 / score out of range.
    rep = {"turns": [{"prompt": "make it better"} for _ in range(20)]}
    m = analyze.compute_metrics(rep, _rub())
    s, _ = analyze.score(m, _rub())
    assert 1.0 <= s["prompt_clarity"] <= 10.0


def test_generic_pattern_not_matched_mid_prompt():
    # F6: a substantive multi-line prompt whose 2nd line starts with "commit"
    # is NOT a generic continuation.
    rep = {"turns": [{"prompt": "Please refactor the parser\ncommit when done"}]}
    m = analyze.compute_metrics(rep, _rub())
    assert m["generic_n"] == 0
    rep2 = {"turns": [{"prompt": "commit the changes"}]}
    assert analyze.compute_metrics(rep2, _rub())["generic_n"] == 1


def test_review_pattern_sourced_from_rubric():
    # F10: is_review must use the rubric pattern, so editing the rubric takes effect.
    rep = {"turns": [{"prompt": "review the diff"}, {"prompt": "check the gaps"}]}
    assert analyze.compute_metrics(rep, _rub())["review_n"] == 2


def test_evidence_cell_escaping():
    # F5: pipes escaped, newlines flattened.
    assert analyze.cell("a | b\nc") == "a \\| b c"


def test_render_is_deterministic():
    # F13: identical inputs + same --now => byte-identical MD and HTML.
    rep, rub, m, s, ev = _build()
    model = analyze.build_report_model(rep, m, s, ev, rub, NOW)
    assert analyze.render_markdown(model) == analyze.render_markdown(model)
    assert analyze.render_html(model) == analyze.render_html(model)


def test_build_report_model_shape():
    rep, rub, m, s, ev = _build()
    model = analyze.build_report_model(rep, m, s, ev, rub, NOW)
    assert set(model) >= {"meta", "overall", "verdict", "at_a_glance",
                          "dimensions", "biggest_spend"}
    assert len(model["dimensions"]) == len(rub["dimensions"])
    for d in model["dimensions"]:
        assert set(d) >= {"id", "label", "score", "evidence", "recommendation"}
        assert isinstance(d["score"], int) and 1 <= d["score"] <= 10


def test_render_html_self_contained():
    import json as _json
    rep, rub, m, s, ev = _build()
    model = analyze.build_report_model(rep, m, s, ev, rub, NOW)
    h = analyze.render_html(model)
    for needle in ["<h1>", "Scorecard", "Findings &amp; recommendations",
                   "Biggest spend", 'class="badge', 'class="sortable"',
                   'id="report-data"', "<style>", "<script>"]:
        assert needle in h, needle
    # no external resources (self-contained / offline)
    assert "http://" not in h and "https://" not in h, "HTML must be self-contained"
    # the data island round-trips back to the model
    island = re.search(r'<script type="application/json" id="report-data">(.*?)</script>', h, re.S).group(1)
    assert _json.loads(island.replace("<\\/", "</")) == model


def test_cli_writes_all_formats_and_from_json():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run(
            [sys.executable, os.path.join(ROOT, "scripts", "analyze.py"), SAMPLE,
             "-o", tmp, "--no-pdf", "--now", NOW.isoformat()],
            capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        for name in ("report.json", "report.md", "report.html", "evidence-pack.json"):
            assert os.path.exists(os.path.join(tmp, name)), name
        # re-render from the structured JSON reproduces MD + HTML byte-for-byte
        with tempfile.TemporaryDirectory() as tmp2:
            r2 = subprocess.run(
                [sys.executable, os.path.join(ROOT, "scripts", "analyze.py"),
                 "--from-json", os.path.join(tmp, "report.json"), "-o", tmp2, "--no-pdf"],
                capture_output=True, text=True)
            assert r2.returncode == 0, r2.stderr
            for name in ("report.md", "report.html"):
                assert open(os.path.join(tmp, name)).read() == open(os.path.join(tmp2, name)).read(), name


def test_cli_survives_bad_overrides():
    # F4 + F5: null / non-numeric override scores must not crash the run.
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        ov = os.path.join(tmp, "ov.json")
        with open(ov, "w") as f:
            json.dump({"code_review": {"score": None, "evidence": "a | b\nc"},
                       "prompt_clarity": {"score": "n/a"},
                       "scope_control": {"score": 9, "evidence": "ok"}}, f)
        r = subprocess.run(
            [sys.executable, os.path.join(ROOT, "scripts", "analyze.py"), SAMPLE,
             "-o", tmp, "--no-pdf", "--now", NOW.isoformat(), "--overrides", ov],
            capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        md = open(os.path.join(tmp, "report.md")).read()
        # Scorecard is the first "| Code review" row (3 cols: Dimension|Score|Evidence).
        # After removing the escaped pipe in the evidence there must be exactly
        # 4 column separators, i.e. the stray '|' didn't break the row.
        row = [l for l in md.splitlines() if l.startswith("| Code review")][0]
        assert "\\|" in row, row
        assert row.replace("\\|", "").count("|") == 4, row


def test_report_template_in_sync():
    # the committed examples/report_template.{md,html} must match what the current
    # renderer produces from examples/report_template.json (keeps samples honest).
    import tempfile
    tmpl = os.path.join(ROOT, "examples", "report_template.json")
    if not os.path.exists(tmpl):
        return
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run(
            [sys.executable, os.path.join(ROOT, "scripts", "analyze.py"),
             "--from-json", tmpl, "-o", tmp, "--no-pdf"],
            capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        for ext in ("md", "html"):
            got = open(os.path.join(tmp, f"report.{ext}")).read()
            want = open(os.path.join(ROOT, "examples", f"report_template.{ext}")).read()
            assert got == want, f"examples/report_template.{ext} is stale; regenerate it"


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
