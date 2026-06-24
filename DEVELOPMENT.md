# Development

Developer notes for **session-analyzer**. For install + usage see [`README.md`](README.md).

## Architecture

Three stages, each a plain Python script (standard library only for the core path):

```
~/.claude/projects/**/*.jsonl
        │  scripts/ingest.py        (parse transcripts → input JSON)
        ▼
session-report.json   ← the INPUT (see SCHEMA.md)
        │  scripts/analyze.py       (compute_metrics → score → session-judge overrides)
        ▼
report.json           ← the canonical structured MODEL (the OUTPUT data)
        │  render_markdown / render_html / render_pdf  (all read ONLY the model)
        ▼
report.md   report.html   report.pdf
```

- `ingest.py` mirrors the proven logic of the sibling `session-report` tool
  (uuid/request dedupe, human-turn detection, Skill/Agent/Bash tool scanning,
  >100k cache-break detection, per-session token spans), reimplemented in Python
  and shaped to the analyzer's input schema.
- `analyze.py` scores, then builds one `report.json` and renders every format from
  it. The judge LLM produces only scores/evidence; all rendering is deterministic
  code — the model never writes markup.
- The interactive HTML uses **progressive enhancement**: tables render fully
  without JS; JS only adds sorting/collapsing. weasyprint renders the same HTML for
  the PDF (JS ignored), so HTML and PDF can't drift.

## Running the scripts directly

```bash
# 1) generate the input JSON from live transcripts
python3 scripts/ingest.py --since 7d -o ./out/session-report.json
python3 scripts/ingest.py --since 30d --project karavan -o ./out/sr.json   # narrow window/project

# 2) grade it → report.json + report.md/html/pdf (+ evidence-pack.json)
python3 scripts/analyze.py ./out/session-report.json -o ./out
python3 scripts/analyze.py examples/sample-report.json -o ./out --no-pdf

# 3) re-render the formats from an existing model, without re-scoring
python3 scripts/analyze.py --from-json ./out/report.json -o ./out
```

`--now <iso-8601>` stamps a fixed timestamp for byte-reproducible output (used by
the golden tests and to regenerate `examples/report_template.*`).

**`ingest.py` caveats:** per-turn `effort` is best-effort (Claude Code records the
chosen effort only in command stdout, not per message); sub-agent token usage rolls
into session totals but not into the spawning turn's token count.

## Tuning

All tunables live in `scripts/rubric.json` — edit there, not the code, to recalibrate:

- `thresholds` — cut-points (cache-break cap, session-token bands, calls/message tiers, fan-out levels, …)
- `scoring` — per-dimension base scores, penalties, bonuses, caps
- `patterns` — regexes that classify prompts (vague / concrete / ui / plan / review / …)
- `dimensions` — weights, 1–10 band anchors, and the canonical recommendation per dimension

## Tests

```bash
python3 tests/test_ingest.py     # parser tests (synthetic transcripts)
python3 tests/test_analyze.py    # grader + render tests
pytest tests/                    # both, if pytest is installed
```

## Dependencies

- Python 3 (standard library only for the core heuristic pass)
- PDF (optional): `weasyprint` — `pip install -r requirements.txt`. If absent,
  `report.json`/`.md`/`.html` are still written and `report.pdf` is skipped.

## Local install / iterate

```bash
claude --plugin-dir /path/to/session-analyzer   # load for a session
/reload-plugins                                  # after edits
claude plugin validate .                         # check manifest + marketplace compliance
```

Versioning: the authoritative version is in `.claude-plugin/plugin.json`. Bump it
on each release (semver) and add a `CHANGELOG.md` entry. The marketplace entry has
no `version`, so committing to the repo propagates updates to installs.

## Files

```
session-analyzer/
  .claude-plugin/plugin.json        # plugin manifest (name, version, metadata)
  .claude-plugin/marketplace.json   # single-plugin marketplace
  commands/session-analyze.md       # the /session-analyze command
  agents/session-judge.md           # the qualitative-scoring subagent
  scripts/ingest.py                 # transcripts → input JSON
  scripts/analyze.py                # input JSON → report.json → md/html/pdf
  scripts/rubric.json               # all tunables
  scripts/brand.css                 # report styling (print/base layer)
  examples/sample-report.json       # sample input
  examples/report_template.*        # sample outputs (json/md/html/pdf)
  tests/                            # test_ingest.py, test_analyze.py
  requirements.txt  SCHEMA.md  CHANGELOG.md  LICENSE  README.md  DEVELOPMENT.md
```
