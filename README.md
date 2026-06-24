# Session Analyzer

A Claude Code plugin that **grades how you use Claude Code**. It scores your
session across 12 prompting / cost / workflow dimensions and produces a report —
an interactive **HTML** page, plus **Markdown** and **PDF** — showing where your
spend leaked and exactly what to change.

It reads the local transcripts Claude Code already keeps in `~/.claude/projects`
(nothing leaves your machine), so the default run needs no setup or arguments.

→ **See a sample report:** [`examples/report_template.html`](examples/report_template.html)
([Markdown](examples/report_template.md) · [PDF](examples/report_template.pdf) ·
[JSON](examples/report_template.json)).

## Install

In Claude Code:

```
/plugin marketplace add https://github.com/arockiaraj1994/session-analyzer
/plugin install session-analyzer@session-analyzer-marketplace
```

## Use

```
/session-analyze
```

That grades your **last 7 days** across all projects. To grade a specific
pre-built report, or choose where output lands:

```
/session-analyze <path-to-session-report.json> [out-dir]
```

## What you get

Output lands in `./session-analyzer/` (or your chosen out-dir):

| File | What it is |
|---|---|
| `report.html` | **Interactive** report — sortable tables, collapsible sections, color-coded scores. Self-contained, opens offline. |
| `report.md` | Same content in Markdown. |
| `report.pdf` | Print-ready A4 (see PDF note below). |
| `report.json` | The structured data behind the report. |

The report leads with your **overall score**, an at-a-glance metrics table, a
**scorecard** (all 12 dimensions, best→worst), and **findings & recommendations**
(worst→best, each with concrete evidence and a one-line fix).

**PDF note:** generating `report.pdf` directly needs the optional `weasyprint`
package. Without it, the other formats are still written — just open `report.html`
in any browser and **Save as PDF** (the HTML is print-optimized to A4).

## How it scores

A **hybrid** engine. Six dimensions (git branches, cache discipline, model/effort,
skills/plugins, cost efficiency, task batching) are computed deterministically from
telemetry. Six (task workflow, review/revisit, code review, prompt clarity, generic
prompts, scope control) get a heuristic proxy that the `session-judge` agent then
refines from a compact evidence pack — never the full transcript, the same cost
discipline the analyzer measures.

## Links

- [`DEVELOPMENT.md`](DEVELOPMENT.md) — architecture, running the scripts directly, tuning, tests
- [`SCHEMA.md`](SCHEMA.md) — the input JSON schema
- [`CHANGELOG.md`](CHANGELOG.md) · [`LICENSE`](LICENSE) (Apache-2.0)
