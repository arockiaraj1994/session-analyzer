# Input schema — session-report intermediate JSON

This describes the **input** to `analyze.py` (`session-report.json`). Do not confuse
it with the **output** `report.json`, which is the scored, structured render model
that `report.md`/`.html`/`.pdf` are generated from — a different shape entirely.

`analyze.py` reads one JSON object. **`scripts/ingest.py` produces this exact shape
automatically** from `~/.claude/projects` transcripts — run it instead of
hand-writing this file (`python3 scripts/ingest.py --since 7d -o session-report.json`).
The schema below is the contract between the two scripts; map a different
`session-report` source to these keys (or adjust the getters in `analyze.py`) only
if you bypass `ingest.py`. All blocks are optional; missing values default to 0 and
that dimension simply scores from what is present.

```jsonc
{
  "meta":   { "window_days": 7 },                 // informational

  "totals": {
    "sessions": 27,
    "human_messages": 270,
    "api_calls": 2743,
    "input_tokens": 303390000,
    "cache_read_tokens": 296600000,               // drives cache hit rate
    "output_tokens": 1746000,
    "cache_breaks_over_100k": 5,                   // used if cache_breaks[] absent
    "max_session_tokens": 71000000                 // used if sessions[] absent
  },

  "skills": {                                      // invocation counts by skill/command
    "clear": 9, "effort": 3, "model": 11,
    "deep-research": 48, "frontend-design": 1
  },

  "git_events": { "branch_creates": 6, "commits": 14, "pushes": 8 },

  "sessions": [                                    // optional; max token size is taken from here
    { "id": "9e4057", "tokens": 71000000, "duration_min": 418 }
  ],

  "cache_breaks": [                                // optional; length = breaks count
    { "uncached": 372985, "total": 389388, "trigger": "effort_switch" }
  ],

  "turns": [                                       // the key evidence source
    {
      "prompt": "Move the Complexity header to left ...",
      "tokens": 11600000,
      "api_calls": 58,
      "subagent_calls": 0,
      "effort": "xhigh",                           // low|medium|high|xhigh
      "model": "opus"
    }
  ]
}
```

## What each block feeds

| Block | Dimensions it informs |
|---|---|
| `totals` | cache discipline, cost efficiency, task batching, at-a-glance |
| `skills` | model/effort selection, skills/plugins, cache discipline (`clear`) |
| `git_events` | git branches |
| `sessions` | cache discipline (largest session) |
| `cache_breaks` | cache discipline |
| `turns` | everything prompt-level: clarity, scope, batching, generic, workflow, review, cost |

`turns` may be the full list or a representative sample (include at least the
most expensive turns and a spread of typical ones). The qualitative proxies and
the judge both read from it, so richer `turns` = better scoring.

## Notes

- **Extra keys are ignored.** Only the keys above are read; anything else (e.g.
  a top-level `subagents` summary block, or extra `totals` fields) is harmless
  and silently skipped. `examples/sample-report.json` includes some of these to
  show a realistic `session-report` payload.
- **Sub-agent fan-out** is read per turn from `turns[].subagent_calls` (the
  "max fan-out in one turn" metric), not from any aggregate `subagents` block.
