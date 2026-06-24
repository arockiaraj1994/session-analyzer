#!/usr/bin/env python3
"""
session-analyzer — grade a Claude Code session-report against 12 dimensions.

Input : session-report's intermediate JSON (see SCHEMA.md)
Output: <out>/report.json  (canonical structured model; renders the rest)
        <out>/report.md, <out>/report.html, <out>/report.pdf
        <out>/evidence-pack.json  (compact, for the session-judge agent)

All three rendered formats are produced deterministically from report.json;
`--from-json report.json` re-renders them without re-scoring.

Hybrid scoring:
  - Heuristic dimensions are scored here, deterministically, from telemetry.
  - judge / hybrid dimensions get a heuristic PROXY here so the script is
    standalone; the session-judge agent then refines those using the rubric
    and the evidence pack (see agents/session-judge.md).
"""
import argparse, json, os, re, sys, datetime, html

HERE = os.path.dirname(os.path.abspath(__file__))


# ----------------------------- loading ------------------------------------
def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def g(d, *path, default=0):
    cur = d
    for k in path:
        if isinstance(cur, dict) and k in cur:
            cur = cur[k]
        else:
            return default
    return cur


# ----------------------------- metrics ------------------------------------
def compute_metrics(rep, rub):
    pat = {k: re.compile(v, re.I | re.M) for k, v in rub["patterns"].items()}
    th = rub["thresholds"]

    totals = rep.get("totals", {})
    skills = rep.get("skills", {})
    git = rep.get("git_events", {})
    turns = rep.get("turns", [])
    sessions = rep.get("sessions", [])
    breaks = rep.get("cache_breaks", [])

    sess_n = g(totals, "sessions") or len(sessions) or 1
    msgs = g(totals, "human_messages") or 1
    api = g(totals, "api_calls")
    inp = g(totals, "input_tokens") or 1
    out = g(totals, "output_tokens")
    cache_read = g(totals, "cache_read_tokens")

    def is_ui(p):       return bool(pat["ui"].search(p))
    def is_vague(p):    return bool(pat["vague"].search(p))
    def is_concrete(p): return bool(pat["concrete_spec"].search(p))
    def is_rework(p):   return bool(pat["rework"].search(p))
    def is_generic(p):  return bool(pat["generic"].search(p))
    def is_scoped(p):   return bool(pat["scoped"].search(p))
    def is_plan(p):     return bool(pat["plan"].search(p))
    def is_open(p):     return bool(pat["open_ended"].search(p))
    def is_review(p):   return bool(pat["review"].search(p))

    edit_turns = [t for t in turns if is_ui(t.get("prompt", "")) or t.get("api_calls", 0) >= 2]
    n_edit = max(len(edit_turns), 1)
    ui_turns = [t for t in turns if is_ui(t.get("prompt", ""))]
    n_ui = max(len(ui_turns), 1)

    micro = [t for t in turns if t.get("api_calls", 0) <= 3 and is_ui(t.get("prompt", ""))]
    expensive_trivial = [t for t in turns
                         if (is_ui(t.get("prompt", "")) or is_vague(t.get("prompt", "")))
                         and t.get("tokens", 0) >= th["expensive_trivial_token_floor"]]
    high_effort = {"high", "xhigh", "x-high", "extra-high"}
    trivial_turns = [t for t in turns if is_ui(t.get("prompt", "")) or is_vague(t.get("prompt", ""))]
    he_trivial = [t for t in trivial_turns if str(t.get("effort", "")).lower() in high_effort]

    vague_n = sum(1 for t in turns if is_vague(t.get("prompt", "")))
    concrete_n = sum(1 for t in turns if is_concrete(t.get("prompt", "")))
    rework_n = sum(1 for t in turns if is_rework(t.get("prompt", "")))
    generic_n = sum(1 for t in turns if is_generic(t.get("prompt", "")))
    scoped_n = sum(1 for t in turns if is_scoped(t.get("prompt", "")))
    plan_n = sum(1 for t in turns if is_plan(t.get("prompt", "")))
    open_n = sum(1 for t in turns if is_open(t.get("prompt", "")) and not is_scoped(t.get("prompt", "")))
    review_n = sum(1 for t in turns if is_review(t.get("prompt", "")))

    # prefer the largest per-session token count; fall back to the totals value
    # when sessions are absent OR present-but-missing a tokens field (else the
    # accurate totals figure would be silently discarded).
    sess_tokens = [v for v in (g(s, "tokens") for s in sessions) if v]
    max_session_tokens = max(sess_tokens) if sess_tokens else g(totals, "max_session_tokens")
    max_fanout = max([t.get("subagent_calls", 0) for t in turns], default=0)
    biggest = sorted(turns, key=lambda t: t.get("tokens", 0), reverse=True)

    # count only breaks that actually crossed the 100k threshold; fall back to
    # the totals tally only when the breaks field is ABSENT (an empty list is a
    # legitimately clean session and must score 0, not inherit a stale total).
    breaks_over = [b for b in breaks
                   if g(b, "total") >= 100000 or g(b, "uncached") >= 100000]
    cache_breaks_n = len(breaks_over) if "cache_breaks" in rep \
        else g(totals, "cache_breaks_over_100k")

    return {
        "sessions": sess_n, "messages": msgs, "api_calls": api, "n_turns": len(turns),
        "input_tokens": inp, "output_tokens": out, "cache_read": cache_read,
        "cache_hit_rate": round(100 * cache_read / inp, 1) if inp else 0,
        "calls_per_msg": round(api / msgs, 2),
        "out_in_ratio": round(out / inp, 4),
        "cache_breaks": cache_breaks_n,
        "clears": skills.get("clear", 0),
        "clears_per_session": round(skills.get("clear", 0) / sess_n, 2),
        "deep_research": skills.get("deep-research", 0),
        "frontend_design": skills.get("frontend-design", 0),
        "effort_switches": skills.get("effort", 0),
        "model_switches": skills.get("model", 0),
        "max_session_tokens": max_session_tokens,
        "max_fanout": max_fanout,
        "branch_creates": git.get("branch_creates", 0),
        "commits": git.get("commits", 0),
        "pushes": git.get("pushes", 0),
        "ui_heavy_ratio": round(len([t for t in turns if is_ui(t.get("prompt", ""))]) / n_edit, 2),
        "n_edit": n_edit, "n_ui": n_ui, "micro": len(micro),
        "micro_ratio": round(len(micro) / n_ui, 2),
        "expensive_trivial": len(expensive_trivial),
        "he_trivial_ratio": round(len(he_trivial) / max(len(trivial_turns), 1), 2),
        "vague_n": vague_n, "concrete_n": concrete_n, "rework_n": rework_n,
        "generic_n": generic_n, "scoped_n": scoped_n, "plan_n": plan_n,
        "open_n": open_n, "review_n": review_n,
        "biggest_turns": biggest[:6],
    }


def clamp(x):
    return max(1.0, min(10.0, round(x, 1)))


# ----------------------------- scoring ------------------------------------
def score(m, rub):
    th = rub["thresholds"]
    sco = rub.get("scoring", {})
    # c(dim, key, fallback): pull a scoring coefficient from the rubric so every
    # tunable lives in rubric.json (per the README contract), with a safe default.
    def c(dim, key, default):
        return g(sco, dim, key, default=default)
    s = {}; ev = {}

    # --- heuristic ---
    git = c("git_branches", "base", 6.0)
    if m["branch_creates"] >= 3: git += c("git_branches", "branch_3plus", 2)
    elif m["branch_creates"] >= 1: git += c("git_branches", "branch_1plus", 1)
    if m["pushes"] > 0: git += c("git_branches", "push_bonus", 1)
    s["git_branches"] = clamp(git)
    ev["git_branches"] = f"{m['branch_creates']} branch creates, {m['commits']} commits, {m['pushes']} pushes."

    cd = c("cache_discipline", "base", 10.0)
    cd -= min(m["cache_breaks"], th["cache_break_cap"]) * th["cache_break_penalty_each"]
    if m["max_session_tokens"] > th["session_tokens_heavy"]: cd -= c("cache_discipline", "session_heavy_penalty", 1.5)
    elif m["max_session_tokens"] > th["session_tokens_high"]: cd -= c("cache_discipline", "session_high_penalty", 1.0)
    if m["clears_per_session"] < th["clears_per_session_floor"]: cd -= c("cache_discipline", "clears_floor_penalty", 0.5)
    s["cache_discipline"] = clamp(cd)
    ev["cache_discipline"] = (f"{m['cache_hit_rate']}% hit, {m['cache_breaks']} breaks >100k, "
                              f"max session {m['max_session_tokens']/1e6:.0f}M, "
                              f"{m['clears']} /clear across {m['sessions']} sessions.")

    me = c("model_effort", "base", 10.0)
    me -= min(m["effort_switches"] + m["model_switches"], c("model_effort", "switch_cap", 12)) * c("model_effort", "switch_penalty_each", 0.3)
    me -= m["he_trivial_ratio"] * c("model_effort", "he_trivial_weight", 4)
    s["model_effort"] = clamp(me)
    ev["model_effort"] = (f"{m['model_switches']} model + {m['effort_switches']} effort switches; "
                          f"{int(m['he_trivial_ratio']*100)}% of trivial turns ran high/xhigh effort.")

    sk = c("skills_plugins", "base", 8.0)
    if m["deep_research"] > th["deep_research_overuse"]: sk -= c("skills_plugins", "deep_research_overuse_penalty", 2)
    elif m["deep_research"] > th["deep_research_watch"]: sk -= c("skills_plugins", "deep_research_watch_penalty", 1)
    if m["ui_heavy_ratio"] > th["ui_heavy_ratio"] and m["frontend_design"] <= c("skills_plugins", "frontend_design_floor", 2):
        sk -= c("skills_plugins", "ui_heavy_penalty", 2)
    s["skills_plugins"] = clamp(sk)
    ev["skills_plugins"] = (f"deep-research {m['deep_research']}x, frontend-design {m['frontend_design']}x "
                            f"against a UI-heavy week (UI ratio {m['ui_heavy_ratio']}).")

    ce = c("cost_efficiency", "base", 10.0) - min(m["expensive_trivial"], c("cost_efficiency", "expensive_trivial_cap", 7)) * c("cost_efficiency", "expensive_trivial_penalty_each", 1.0)
    s["cost_efficiency"] = clamp(ce)
    ev["cost_efficiency"] = (f"{m['expensive_trivial']} trivial/UI turns over "
                             f"{th['expensive_trivial_token_floor']/1e6:.0f}M tokens; "
                             f"output:input ratio {m['out_in_ratio']}.")

    tb = c("task_batching", "base", 10.0)
    cpm = m["calls_per_msg"]
    if cpm > th["calls_per_msg_high"]: tb -= c("task_batching", "cpm_high_penalty", 3)
    elif cpm > th["calls_per_msg_mid"]: tb -= c("task_batching", "cpm_mid_penalty", 2)
    elif cpm > th["calls_per_msg_low"]: tb -= c("task_batching", "cpm_low_penalty", 1)
    tb -= m["micro_ratio"] * c("task_batching", "micro_ratio_weight", 6)
    s["task_batching"] = clamp(tb)
    ev["task_batching"] = f"{cpm} API calls/message; {m['micro']} single-shot UI tweak turns ({int(m['micro_ratio']*100)}% of edits)."

    # --- hybrid / judge PROXIES (refined by session-judge) ---
    # denominator is the total turn count so the vague/concrete ratios stay in
    # [0,1] (vague_n/concrete_n count all turns, not just UI turns).
    nt = max(m["n_turns"], 1)
    pc = (c("prompt_clarity", "base", 8.0)
          - (m["vague_n"] / nt) * c("prompt_clarity", "vague_weight", 7)
          + (m["concrete_n"] / nt) * c("prompt_clarity", "concrete_weight", 1.5)
          - min(m["rework_n"], c("prompt_clarity", "rework_cap", 5)) * c("prompt_clarity", "rework_penalty_each", 0.4))
    s["prompt_clarity"] = clamp(pc)
    ev["prompt_clarity"] = f"{m['vague_n']} vague vs {m['concrete_n']} concrete prompts; {m['rework_n']} rework turns."

    sc = c("scope_control", "base", 8.0)
    if m["max_fanout"] > th["subagent_fanout_high"]: sc -= c("scope_control", "fanout_high_penalty", 3)
    elif m["max_fanout"] > th["subagent_fanout_watch"]: sc -= c("scope_control", "fanout_watch_penalty", 2)
    sc -= min(m["open_n"], c("scope_control", "open_cap", 5)) * c("scope_control", "open_penalty_each", 0.5)
    sc += min(m["scoped_n"], c("scope_control", "scoped_cap", 4)) * c("scope_control", "scoped_bonus_each", 0.3)
    s["scope_control"] = clamp(sc)
    ev["scope_control"] = f"max {m['max_fanout']} subagents in one turn; {m['open_n']} unscoped open-ended asks, {m['scoped_n']} explicitly scoped."

    s["task_workflow"] = clamp(c("task_workflow", "base", 4.0) + min(m["plan_n"], c("task_workflow", "plan_cap", 5)) * c("task_workflow", "plan_bonus_each", 0.6))
    ev["task_workflow"] = f"{m['plan_n']} prompts asked for a plan / clarifying questions."

    s["review_revisit"] = clamp(c("review_revisit", "base", 4.0) + min(m["review_n"], c("review_revisit", "review_cap", 6)) * c("review_revisit", "review_bonus_each", 0.6))
    ev["review_revisit"] = f"{m['review_n']} explicit review / gap-check prompts."

    s["code_review"] = clamp(c("code_review", "base", 5.0) + (c("code_review", "review_present_bonus", 2) if m["review_n"] > 0 else 0))
    ev["code_review"] = f"{m['review_n']} review prompts; effort not differentiated between review and implementation."

    s["generic_prompts"] = clamp(c("generic_prompts", "base", 8.0) - min(m["generic_n"], c("generic_prompts", "generic_cap", 8)) * c("generic_prompts", "generic_penalty_each", 0.5))
    ev["generic_prompts"] = f"{m['generic_n']} bare continuation prompts (yes / continue / approved / make the changes)."

    return s, ev


# ----------------------------- evidence pack ------------------------------
def evidence_pack(rep, m, s, ev, rub, now):
    judge_dims = [d["id"] for d in rub["dimensions"] if d["engine"] in ("judge", "hybrid")]
    return {
        "generated_at": now.isoformat(),
        "metrics": {k: v for k, v in m.items() if k != "biggest_turns"},
        "proxy_scores": s,
        "proxy_evidence": ev,
        "dimensions_for_judge": judge_dims,
        "sample_prompts": {
            "most_expensive": [{"prompt": t.get("prompt", "")[:240], "tokens": t.get("tokens"),
                                "api_calls": t.get("api_calls"), "subagent_calls": t.get("subagent_calls"),
                                "effort": t.get("effort")} for t in m["biggest_turns"]],
        },
    }


# ----------------------------- rendering ----------------------------------
def cell(x):
    """Markdown-table-safe: escape pipes and flatten newlines so a stray
    character in (judge-authored) evidence can't corrupt the row/table."""
    return str(x).replace("|", "\\|").replace("\n", " ").strip()


def esc(x):
    """HTML-escape dynamic text for the HTML report."""
    return html.escape(str(x), quote=True)


def _band_class(score):
    return ("s-low" if score < 4 else "s-mid" if score < 7
            else "s-good" if score < 9 else "s-high")


# ----- the single structured model that every renderer consumes -----
def build_report_model(rep, m, s, ev, rub, now):
    meta = rep.get("meta", {})
    dims = rub["dimensions"]
    weights = {d["id"]: d.get("weight", 1.0) for d in dims}
    overall = round(sum(s[d["id"]] * weights[d["id"]] for d in dims) / sum(weights.values()), 1)
    verdict = ("Strong engineering mechanics held back by economics." if overall < 6
               else "Healthy, efficient usage with room to tighten." if overall < 8
               else "Mature, cost-disciplined usage.")
    return {
        "meta": {
            "generated": now.date().isoformat(),
            "window_days": meta.get("window_days", "?"),
            "rubric_version": rub.get("version", "?"),
            "engine": "hybrid (heuristic + judge)",
        },
        "overall": overall,
        "verdict": verdict,
        "at_a_glance": [
            {"label": "Input tokens", "value": f"{m['input_tokens']/1e6:.0f} M"},
            {"label": "Cache hit rate", "value": f"{m['cache_hit_rate']} %"},
            {"label": "Output tokens", "value": f"{m['output_tokens']/1e6:.2f} M"},
            {"label": "Sessions / messages / API calls",
             "value": f"{m['sessions']} / {m['messages']} / {m['api_calls']}"},
            {"label": "API calls per message", "value": f"{m['calls_per_msg']}"},
            {"label": "Cache breaks >100k", "value": f"{m['cache_breaks']}"},
            {"label": "Largest single session", "value": f"{m['max_session_tokens']/1e6:.0f} M tokens"},
            {"label": "Max sub-agent fan-out (one turn)", "value": f"{m['max_fanout']}"},
        ],
        # one round to an integer, used everywhere (F1 invariant)
        "dimensions": [
            {"id": d["id"], "label": d["label"], "score": int(round(s[d["id"]])),
             "engine": d.get("engine", ""), "evidence": ev[d["id"]],
             "recommendation": d.get("recommendation", "")}
            for d in dims
        ],
        "biggest_spend": [
            {"prompt": (t.get("prompt", "") or "")[:160],
             "tokens_m": round(t.get("tokens", 0) / 1e6, 1),
             "api_calls": t.get("api_calls", 0),
             "subagent_calls": t.get("subagent_calls", 0)}
            for t in m.get("biggest_turns", [])
        ],
    }


def render_markdown(model):
    me = model["meta"]
    dims = model["dimensions"]
    L = []
    L.append("# Claude Code Session Analysis\n")
    L.append(f"_Generated {me['generated']} · window: {me['window_days']} days · "
             f"engine: {me['engine']} · rubric v{me['rubric_version']}_\n")

    L.append(f"## Overall: {model['overall']} / 10\n")
    L.append(model["verdict"] + "\n")

    L.append("## At a glance\n")
    L.append("| Metric | Value |")
    L.append("|---|---|")
    for r in model["at_a_glance"]:
        L.append(f"| {cell(r['label'])} | {cell(r['value'])} |")
    L.append("")

    L.append("## Scorecard\n")
    L.append("| Dimension | Score | Evidence |")
    L.append("|---|:--:|---|")
    for d in sorted(dims, key=lambda d: d["score"], reverse=True):
        L.append(f"| {cell(d['label'])} | **{d['score']}** | {cell(d['evidence'])} |")
    L.append("")

    L.append("## Findings & recommendations (lowest scores first)\n")
    L.append("| Dimension | Score | Evidence | Recommended fix |")
    L.append("|---|:--:|---|---|")
    for d in sorted(dims, key=lambda d: d["score"]):
        L.append(f"| {cell(d['label'])} | {d['score']}/10 | {cell(d['evidence'])} | {cell(d['recommendation'])} |")
    L.append("")

    L.append("## Biggest spend (turns to learn from)\n")
    L.append("| Prompt (truncated) | Tokens | API calls | Sub-agents |")
    L.append("|---|--:|--:|--:|")
    for t in model["biggest_spend"]:
        L.append(f"| {cell(t['prompt'])[:70]} | {t['tokens_m']}M | {t['api_calls']} | {t['subagent_calls']} |")
    L.append("")
    L.append("---")
    L.append("_Judge/hybrid dimensions are refined by the session-judge agent; "
             "the rest are computed directly from telemetry._")
    return "\n".join(L)


BRAND_CSS = os.path.join(HERE, "brand.css")

# Screen-only layout + interactive affordances + score badges. brand.css (the
# print/base layer) is inlined ahead of this and applies to weasyprint too.
SCREEN_CSS = """
.badge { display:inline-block; min-width:1.4em; padding:1px 8px; border-radius:10px;
         color:#fff !important; font-weight:700; text-align:center;
         -webkit-print-color-adjust:exact; print-color-adjust:exact; }
.s-low  { background:#C0392B; }
.s-mid  { background:#E67E22; }
.s-good { background:#2E86C1; }
.s-high { background:#1E8449; }
.overall-num { font-size:30pt; font-weight:800; color:#042C71; }
.verdict { color:#6D788E; font-style:italic; }
.hint { color:#6D788E; font-size:9pt; }
@media screen {
  body { max-width:980px; margin:24px auto; padding:0 20px; }
  .section > h2 { cursor:pointer; user-select:none; }
  .section > h2::before { content:"\\25BE  "; color:#18B1DE; font-size:0.8em; }
  .section.collapsed > h2::before { content:"\\25B8  "; }
  .section.collapsed > .body { display:none; }
  table.sortable th { cursor:pointer; }
  table.sortable th.sort-asc::after { content:" \\25B2"; }
  table.sortable th.sort-desc::after { content:" \\25BC"; }
  tbody tr:hover td { background:#eef6f9; }
}
@media print {
  .section > h2::before, table.sortable th::after { content:"" !important; }
  .section.collapsed > .body { display:block !important; }
  .hint { display:none; }
}
"""

REPORT_JS = """
document.querySelectorAll('.section > h2').forEach(function(h){
  h.addEventListener('click', function(){ h.parentElement.classList.toggle('collapsed'); });
});
function cellVal(td, num){
  var v = td.getAttribute('data-val'); if (v === null) v = td.textContent;
  return num ? (parseFloat(v) || 0) : v.toLowerCase();
}
document.querySelectorAll('table.sortable').forEach(function(tbl){
  var ths = tbl.tHead.rows[0].cells;
  Array.prototype.forEach.call(ths, function(th, idx){
    th.addEventListener('click', function(){
      var asc = !th.classList.contains('sort-asc');
      Array.prototype.forEach.call(ths, function(o){ o.classList.remove('sort-asc','sort-desc'); });
      th.classList.add(asc ? 'sort-asc' : 'sort-desc');
      var num = th.getAttribute('data-sort') === 'num';
      var body = tbl.tBodies[0];
      Array.prototype.slice.call(body.rows).sort(function(a, b){
        var x = cellVal(a.cells[idx], num), y = cellVal(b.cells[idx], num);
        return x < y ? (asc ? -1 : 1) : x > y ? (asc ? 1 : -1) : 0;
      }).forEach(function(r){ body.appendChild(r); });
    });
  });
});
"""


def render_html(model):
    css = ""
    if os.path.exists(BRAND_CSS):
        with open(BRAND_CSS, encoding="utf-8") as f:
            css = f.read()
    css += SCREEN_CSS
    me = model["meta"]
    dims = model["dimensions"]

    def badge(score):
        return f'<span class="badge {_band_class(score)}">{score}</span>'

    def section(title, inner):
        return (f'<div class="section"><h2>{title}</h2>'
                f'<div class="body">{inner}</div></div>')

    P = ["<h1>Claude Code Session Analysis</h1>",
         f'<p class="verdict">Generated {esc(me["generated"])} · window: '
         f'{esc(me["window_days"])} days · engine: {esc(me["engine"])} · '
         f'rubric v{esc(me["rubric_version"])}</p>']

    P.append(section("Overall",
             f'<p><span class="overall-num">{esc(model["overall"])}</span> / 10</p>'
             f'<p class="verdict">{esc(model["verdict"])}</p>'))

    rows = "".join(f'<tr><td>{esc(r["label"])}</td><td>{esc(r["value"])}</td></tr>'
                   for r in model["at_a_glance"])
    P.append(section("At a glance",
             f'<table><thead><tr><th>Metric</th><th>Value</th></tr></thead>'
             f'<tbody>{rows}</tbody></table>'))

    rows = "".join(
        f'<tr><td>{esc(d["label"])}</td>'
        f'<td data-val="{d["score"]}">{badge(d["score"])}</td>'
        f'<td>{esc(d["evidence"])}</td></tr>'
        for d in sorted(dims, key=lambda d: d["score"], reverse=True))
    P.append(section("Scorecard",
             '<p class="hint">Click a column header to sort.</p>'
             '<table class="sortable"><thead><tr><th>Dimension</th>'
             '<th data-sort="num">Score</th><th>Evidence</th></tr></thead>'
             f'<tbody>{rows}</tbody></table>'))

    rows = "".join(
        f'<tr><td>{esc(d["label"])}</td>'
        f'<td data-val="{d["score"]}">{badge(d["score"])}</td>'
        f'<td>{esc(d["evidence"])}</td><td>{esc(d["recommendation"])}</td></tr>'
        for d in sorted(dims, key=lambda d: d["score"]))
    P.append(section("Findings &amp; recommendations",
             '<p class="hint">Lowest scores first. Click a column header to sort.</p>'
             '<table class="sortable"><thead><tr><th>Dimension</th>'
             '<th data-sort="num">Score</th><th>Evidence</th>'
             '<th>Recommended fix</th></tr></thead>'
             f'<tbody>{rows}</tbody></table>'))

    rows = "".join(
        f'<tr><td>{esc(t["prompt"])}</td>'
        f'<td data-val="{t["tokens_m"]}">{esc(t["tokens_m"])}</td>'
        f'<td data-val="{t["api_calls"]}">{esc(t["api_calls"])}</td>'
        f'<td data-val="{t["subagent_calls"]}">{esc(t["subagent_calls"])}</td></tr>'
        for t in model["biggest_spend"])
    P.append(section("Biggest spend (turns to learn from)",
             '<table class="sortable"><thead><tr><th>Prompt</th>'
             '<th data-sort="num">Tokens (M)</th><th data-sort="num">API calls</th>'
             '<th data-sort="num">Sub-agents</th></tr></thead>'
             f'<tbody>{rows}</tbody></table>'))

    P.append('<hr><p class="hint">Judge/hybrid dimensions are refined by the '
             'session-judge agent; the rest are computed directly from telemetry.</p>')

    # data island: raw JSON (NOT html-escaped); only neutralize </script>
    data = json.dumps(model).replace("</", "<\\/")
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>Claude Code Session Analysis</title>'
        f'<style>{css}</style></head><body>'
        + "\n".join(P)
        + f'\n<script type="application/json" id="report-data">{data}</script>'
        + f'\n<script>{REPORT_JS}</script></body></html>'
    )


def render_pdf(model, out_pdf):
    try:
        from weasyprint import HTML
    except Exception as e:
        sys.stderr.write(f"[pdf] skipped (weasyprint not installed: {e}). "
                         "Open report.html and Save as PDF, or `pip install weasyprint`.\n")
        return False
    HTML(string=render_html(model)).write_pdf(out_pdf)
    return True


# ----------------------------- main ---------------------------------------
def main():
    ap = argparse.ArgumentParser(description="Grade a Claude Code session report and render MD/HTML/PDF.")
    ap.add_argument("report", nargs="?", help="path to session-report intermediate JSON")
    ap.add_argument("-o", "--out-dir", default=".")
    ap.add_argument("--rubric", default=os.path.join(HERE, "rubric.json"))
    ap.add_argument("--overrides", default=None,
                    help="JSON of judge-refined scores: {dim_id: {score, evidence}}")
    ap.add_argument("--from-json", default=None,
                    help="re-render formats from an existing report.json (skips scoring)")
    ap.add_argument("--now", default=None,
                    help="ISO-8601 timestamp to stamp into output for reproducible "
                         "runs; defaults to current UTC time")
    ap.add_argument("--no-pdf", action="store_true")
    a = ap.parse_args()

    now = datetime.datetime.fromisoformat(a.now) if a.now else \
        datetime.datetime.now(datetime.timezone.utc)
    os.makedirs(a.out_dir, exist_ok=True)

    pack = None
    if a.from_json:
        model = load_json(a.from_json)
    else:
        if not a.report:
            ap.error("a report path is required (or use --from-json)")
        rep = load_json(a.report)
        rub = load_json(a.rubric)
        m = compute_metrics(rep, rub)
        s, ev = score(m, rub)

        if a.overrides and not os.path.exists(a.overrides):
            sys.stderr.write(f"[overrides] file not found: {a.overrides}; "
                             "report uses proxy scores only.\n")
        if a.overrides and os.path.exists(a.overrides):
            ov = load_json(a.overrides)
            judge_dims = {d["id"] for d in rub["dimensions"] if d["engine"] in ("judge", "hybrid")}
            for dim, val in ov.items():
                if dim in judge_dims and isinstance(val, dict):
                    if "score" in val:
                        try:
                            s[dim] = clamp(float(val["score"]))
                        except (TypeError, ValueError):
                            sys.stderr.write(f"[overrides] non-numeric score for '{dim}': "
                                             f"{val.get('score')!r}; keeping proxy.\n")
                    if val.get("evidence"):
                        ev[dim] = val["evidence"]
        pack = evidence_pack(rep, m, s, ev, rub, now)
        model = build_report_model(rep, m, s, ev, rub, now)

    json_path = os.path.join(a.out_dir, "report.json")
    md_path = os.path.join(a.out_dir, "report.md")
    html_path = os.path.join(a.out_dir, "report.html")
    pdf_path = os.path.join(a.out_dir, "report.pdf")
    ep_path = os.path.join(a.out_dir, "evidence-pack.json")

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(model, f, indent=2)
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(render_markdown(model))
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(render_html(model))
    if pack is not None:
        with open(ep_path, "w", encoding="utf-8") as f:
            json.dump(pack, f, indent=2)

    pdf_done = render_pdf(model, pdf_path) if not a.no_pdf else False

    print(f"overall={model['overall']}")
    print(f"json={json_path}")
    print(f"markdown={md_path}")
    print(f"html={html_path}")
    if pack is not None:
        print(f"evidence={ep_path}")
    if pdf_done:
        print(f"pdf={pdf_path}")


if __name__ == "__main__":
    main()
