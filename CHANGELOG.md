# Changelog

All notable changes to **session-analyzer** are documented here. The format is
based on [Keep a Changelog](https://keepachangelog.com/), and the project follows
[Semantic Versioning](https://semver.org/). The authoritative version lives in
`.claude-plugin/plugin.json`.

## [1.2.0] - 2026-06-24

### Added
- **Structured `report.json`** — a single canonical model that every output is
  rendered from. `analyze.py --from-json report.json` re-renders the formats
  without re-scoring.
- **Interactive HTML report** (`report.html`) — self-contained (inline CSS/JS),
  sortable tables, collapsible sections, color-coded score badges. Renders fully
  without JavaScript (progressive enhancement).
- Sample outputs under `examples/` (`report_template.{json,md,html,pdf}`).
- `LICENSE` (Apache-2.0), `CHANGELOG.md`, `DEVELOPMENT.md`.
- Plugin manifest metadata: `displayName`, `license`, `homepage`, `repository`.

### Changed
- PDF is now rendered from the same HTML (weasyprint); **dropped the `markdown`
  dependency**. weasyprint is optional — without it, open `report.html` and
  "Save as PDF".
- Scorecard dropped the cryptic **Engine** column; **Findings & recommendations**
  is now a scannable table instead of prose blocks.
- README rewritten for end users; developer detail moved to `DEVELOPMENT.md`.
- `commands/session-analyze.md` scopes the subagent via `Agent(session-judge)`.

## [1.1.0] - 2026-06-24

### Added
- `scripts/ingest.py` — builds the session-report intermediate JSON directly from
  `~/.claude/projects` transcripts, so `/session-analyze` with no argument grades
  your live usage end-to-end.

### Changed
- Output files renamed to `report.md` / `report.pdf`; default output directory is
  `./session-analyzer`.

## [1.0.0] - 2026-06-24

### Added
- Initial release: hybrid grader (`scripts/analyze.py` + `session-judge` agent)
  scoring a session across 12 dimensions from `scripts/rubric.json`, with a
  Markdown + PDF report and the `/session-analyze` command.
