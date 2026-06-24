---
description: Grade a Claude Code session across 12 dimensions and produce an interactive HTML + Markdown + PDF report. With no argument, generates it from your live ~/.claude/projects transcripts (last 7 days).
argument-hint: "[path-to-session-report.json] [out-dir]"
allowed-tools: Bash, Read, Write, Agent(session-judge)
---

You are running the **session-analyzer**. Goal: turn a session-report's intermediate JSON into a scored Markdown + PDF report. Use the hybrid engine — heuristics are computed by the script; you refine only the judge/hybrid dimensions.

Inputs (both optional):
- `$1` = path to a session-report intermediate JSON. **If omitted**, the report is generated from your live transcripts (`~/.claude/projects`, last 7 days) via `scripts/ingest.py`.
- `$2` = output directory (default `./session-analyzer`).

Each Bash step re-derives `OUT` and `REPORT` locally (shell state does not carry between steps; the `$1`/`$2` tokens are filled in by the command processor before the shell runs).

Steps — do these in order, do not skip:

1. **Resolve input + heuristic pass + evidence pack.** Run:
   ```bash
   OUT="$2"; OUT="${OUT:-./session-analyzer}"; mkdir -p "$OUT"
   REPORT="$1"
   if [ -z "$REPORT" ]; then
     REPORT="$OUT/session-report.json"
     python3 "${CLAUDE_PLUGIN_ROOT}/scripts/ingest.py" --since 7d -o "$REPORT"
   fi
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/analyze.py" "$REPORT" -o "$OUT"
   ```
   This writes (under `$OUT`) `session-report.json` (only when generated), `report.json` (the canonical structured model), and the rendered `report.md`, `report.html` (interactive), `report.pdf` (if weasyprint is installed), plus `evidence-pack.json`.

2. **Judge pass.** Launch the `session-judge` subagent (via the Agent tool) with the contents of `$OUT/evidence-pack.json` and `${CLAUDE_PLUGIN_ROOT}/scripts/rubric.json`. It returns refined scores + evidence for the judge/hybrid dimensions only. Save its JSON to `$OUT/overrides.json`.

   Keep the judge cheap: it reads the evidence pack, **not** the full session report. Do not re-read the raw JSON into the judge.

3. **Final render.** Re-run the script with the overrides so the judge's scores replace the proxies:
   ```bash
   OUT="$2"; OUT="${OUT:-./session-analyzer}"
   REPORT="$1"; [ -z "$REPORT" ] && REPORT="$OUT/session-report.json"
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/analyze.py" "$REPORT" -o "$OUT" --overrides "$OUT/overrides.json"
   ```

4. **Report back.** Show the overall score and the 12-row scorecard as a table in chat, then give the paths to the `.html` (interactive), `.md`, and `.pdf`. Lead with the three lowest-scoring dimensions and their one-line fixes. Keep it tight.

Do not edit the heuristic scores — they are deterministic by design. Only the judge/hybrid dimensions are yours to set.
