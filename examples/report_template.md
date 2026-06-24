# Claude Code Session Analysis

_Generated 2026-06-24 · window: 7 days · engine: hybrid (heuristic + judge) · rubric v1.0.0_

## Overall: 5.1 / 10

Strong engineering mechanics held back by economics.

## At a glance

| Metric | Value |
|---|---|
| Input tokens | 303 M |
| Cache hit rate | 97.8 % |
| Output tokens | 1.75 M |
| Sessions / messages / API calls | 27 / 270 / 2743 |
| API calls per message | 10.16 |
| Cache breaks >100k | 5 |
| Largest single session | 71 M tokens |
| Max sub-agent fan-out (one turn) | 67 |

## Scorecard

| Dimension | Score | Evidence |
|---|:--:|---|
| Git branches | **9** | 6 branch creates, 14 commits, 8 pushes. |
| Task workflow / plan | **7** | 8 prompts asked for a plan / clarifying questions. |
| Review / revisit plan | **7** | 5 explicit review / gap-check prompts. |
| Code review | **7** | 5 review prompts; effort not differentiated between review and implementation. |
| Prompt clarity | **6** | 6 vague vs 4 concrete prompts; 3 rework turns. |
| Cache / context discipline | **5** | 97.8% hit, 5 breaks >100k, max session 71M, 9 /clear across 27 sessions. |
| Model / effort selection | **4** | 11 model + 3 effort switches; 72% of trivial turns ran high/xhigh effort. |
| Skills / plugins | **4** | deep-research 48x, frontend-design 1x against a UI-heavy week (UI ratio 0.66). |
| Generic prompts | **4** | 8 bare continuation prompts (yes / continue / approved / make the changes). |
| Scope control | **4** | max 67 subagents in one turn; 3 unscoped open-ended asks, 3 explicitly scoped. |
| Cost efficiency | **3** | 7 trivial/UI turns over 3M tokens; output:input ratio 0.0058. |
| Task batching | **3** | 10.16 API calls/message; 16 single-shot UI tweak turns (64% of edits). |

## Findings & recommendations (lowest scores first)

| Dimension | Score | Evidence | Recommended fix |
|---|:--:|---|---|
| Cost efficiency | 3/10 | 7 trivial/UI turns over 3M tokens; output:input ratio 0.0058. | Stop spending 3–11M tokens on single CSS nudges. The fix is batching + smaller model + session resets. |
| Task batching | 3/10 | 10.16 API calls/message; 16 single-shot UI tweak turns (64% of edits). | Your #1 lever. Collect 5–8 nits → one numbered list. Collapses 8 cache reads into 1. |
| Model / effort selection | 4/10 | 11 model + 3 effort switches; 72% of trivial turns ran high/xhigh effort. | Set model+effort once at session start (mid-stream switches wipe cache). Sonnet 4.6 + medium for CSS/layout; xhigh/Opus only for MCP, tests, merge conflicts. |
| Skills / plugins | 4/10 | deep-research 48x, frontend-design 1x against a UI-heavy week (UI ratio 0.66). | Invoke frontend-design up front for the aesthetic pass. Swap most deep-research for targeted web_search. |
| Generic prompts | 4/10 | 8 bare continuation prompts (yes / continue / approved / make the changes). | "Yes, make the changes" is fine only when scope is bounded. Add a cap: "make these 3 changes, don't touch X." |
| Scope control | 4/10 | max 67 subagents in one turn; 3 unscoped open-ended asks, 3 explicitly scoped. | Apply the same guardrail to design exploration that you use elsewhere: "give me 3 options, ≤1 subagent, don't implement." |
| Cache / context discipline | 5/10 | 97.8% hit, 5 breaks >100k, max session 71M, 9 /clear across 27 sessions. | /clear between unrelated tasks; never pixel-tweak inside a 50M-token session. Start a fresh session for the polish pass. |
| Prompt clarity | 6/10 | 6 vague vs 4 concrete prompts; 3 rework turns. | Replace aesthetic vibes ("TOO many lines", "premium feel") with concrete specs ("reduce row borders to one 1px divider, 12px gap"). Vague visual = rework loop. |
| Task workflow / plan | 7/10 | 8 prompts asked for a plan / clarifying questions. | Make "plan first, ask questions, then execute" the default for all multi-file work — not just the cases where you remembered to type it. |
| Review / revisit plan | 7/10 | 5 explicit review / gap-check prompts. | Keep the "review changes, check gaps, don't break function" pass — but run it before commit as a standing step, not occasionally. |
| Code review | 7/10 | 5 review prompts; effort not differentiated between review and implementation. | Route the review pass to Opus/xhigh; route the implementation to Sonnet. Right now both share one effort setting. |
| Git branches | 9/10 | 6 branch creates, 14 commits, 8 pushes. | Already strong. Only add: open a PR earlier so review/CI runs while you iterate, instead of batching everything to one end-of-block push. |

## Biggest spend (turns to learn from)

| Prompt (truncated) | Tokens | API calls | Sub-agents |
|---|--:|--:|--:|
| Yes make the changes and update the relevant docs | 36.5M | 145 | 0 |
| Now focus on the Topology screen - bring the same premium feel. Do a d | 15.2M | 82 | 8 |
| Move the Complexity header to left and stats should be full name | 11.6M | 58 | 0 |
| Bug: When starting dev mode the UI keep switching tabs | 9.8M | 23 | 0 |
| Approved the plan | 8.9M | 65 | 0 |
| Here is the Integration UI, build an awesome UI. Create new git branch | 8.8M | 154 | 4 |

---
_Judge/hybrid dimensions are refined by the session-judge agent; the rest are computed directly from telemetry._