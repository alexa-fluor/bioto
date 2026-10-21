#!/usr/bin/env python
"""
ScholarPeer-style peer review (Goyal et al., arXiv:2601.22638) of a markdown report. Default
backend: Claude Sonnet through the Claude Code CLI with its WebSearch/WebFetch tools (scripts/
claude_call.py, one fresh session per call). Alternative: Gemini + Google Search grounding.

  python scripts/scholarpeer.py reports/report_v1.md [--cutoff YYYY-MM-DD] [--k 3] [--nqa 10]
                                [--out state/reviews] [--fresh] [--backend sonnet|gemini]

Pipeline: summarizer -> literature review -> k x literature expansion -> sub-domain historian
-> baseline scout -> question generators (novelty + other) -> answer generators -> review.
Every intermediate lands in <out>/<report-stem>/ and is reused on rerun unless --fresh, so a
review is auditable and resumable. Only the markdown report is read (PDFs are refused).
Design rules: search-enabled steps get JSON via prompt text (Gemini cannot combine search
with responseSchema); review.json must validate against schemas/verdicts/review.json, with one
repair call, then we fail loudly. Default call count: 1+1+k+1+1+2+nqa+1 = 20 (+1 on repair).

Search fallback (gemini backend only; the sonnet backend always searches the web): when Gemini grounding is unavailable (free-tier 429 quota, or GEMINI_SEARCH=off)
each search step runs as two calls instead: a non-search call proposes 3-6 queries, which we run
through OUR retrieval (discover.py openalex/s2/arxiv, + the structure index if built), honouring
--cutoff; the top <=25 deduped records are then given to the same step prompt without the search
tool. Artifacts record "search_mode": "google"|"fallback" and the sources used; the summary line
counts the extra calls (n_fallback_query_calls) and wasted grounding attempts.
"""
import argparse, collections, json, pathlib, re, sys
import jsonschema
from common import ROOT, logger, set_activity, log_failure
import gemini, claude_call

log = logger("scholarpeer")
N_CALLS = 0
N_QUERY_CALLS = 0       # extra calls spent generating fallback search queries
N_GROUNDING_FAILED = 0  # search calls that came back GroundingUnavailable (counted in N_CALLS)
SEARCH_LOG = []         # one entry per search-enabled step, for the summary and artifacts
MAX_CTX = 25
BACKEND = "sonnet"      # set from --backend in main()

REF_SCHEMA_TXT = """Each reference is an object with exactly these keys:
{"title","venue_year","authors","is_foundational"(bool),"is_sota_candidate"(bool),"is_dataset"(bool),
 "is_survey"(bool),"core_method","datasets_and_performance","known_limitations"}
Put concrete numbers (metric, value, benchmark) in datasets_and_performance whenever you find them."""

# ---- Role: Summarizer -------------------------------------------------------------------------
P_SUMMARIZER = """You are the Summarizer of a peer-review system for computational biology.
Read the technical report below and write a dense summary (about 300 words, plain text) covering:
the core claims, the proposed method (mechanism, inputs, training), and the evidence reported
(datasets, splits, baselines, metrics, seeds, key numbers, ablations). Do not judge the work and
do not add outside knowledge.

REPORT:
{report}"""

# ---- Role: Literature Review agent (search-enabled) -------------------------------------------
P_LITREVIEW = """You are the Literature Review agent of a peer-review system. From the summary below,
identify the broad domain, sub-field and core problem. Then use Google Search, iteratively, to
collect about 30-50 significant works: foundational papers, key datasets and benchmarks, recent
state of the art, direct competitors, and surveys. Extract specific performance numbers.
{cutoff}
{refs}
Return ONLY JSON (no commentary):
{{"domain_analysis": {{"broad_domain","sub_field","common_datasets":[],"standard_metrics":[]}},
  "references": [ ... ]}}

SUMMARY:
{summary}"""

# ---- Role: Literature Expansion agent (search-enabled, run k times) ---------------------------
P_EXPAND = """You are the Literature Expansion agent. Audit the current reference list for gaps:
missing foundational works, missing dataset-introducing papers, temporal gaps (recent years
thin), missing direct competitors. Run targeted Google Searches to fill them. Never repeat a work
already listed. {cutoff}
{refs}
Return ONLY a JSON list of NEW reference objects (empty list if nothing is missing).

CURRENT REFERENCES:
{current}

SUMMARY OF THE REPORT UNDER REVIEW:
{summary}"""

# ---- Role: Sub-Domain Historian ---------------------------------------------------------------
P_HISTORIAN = """You are the Sub-Domain Historian. From the reference list, write a 300-400 word
markdown narrative with three sections: "## Domain history" (how the dominant paradigm changed
over time), "## Open problems" (what the most recent work calls unsolved), "## Significance
criteria" (what counts as a significant contribution in this sub-field today).

REFERENCES:
{current}"""

# ---- Role: Baseline Scout (search-enabled) ----------------------------------------------------
P_SCOUT = """You are the Baseline Scout. Identify the report's domain, datasets and baselines. Using
Google Search over roughly the last three years, find state-of-the-art competitors and datasets
the report omits. {cutoff}
Return ONLY JSON:
{{"missing_baselines":[{{"name","reference","reason"}}],"missing_datasets":[{{"name","reference","reason"}}]}}

SUMMARY:
{summary}

DOMAIN ANALYSIS AND KNOWN REFERENCES:
{current}"""

# ---- Role: Question Generator (a) novelty -----------------------------------------------------
P_QGEN_NOVELTY = """You are the Novelty Question Generator. List the main contribution claims of the
report, then write exactly {n} direct questions, at most one per claim, each phrased so that
answering it by literature search would surface conflicting or closely related prior art.
Return ONLY a JSON list of {n} strings.

SUMMARY:
{summary}"""

# ---- Role: Question Generator (b) other aspects -----------------------------------------------
P_QGEN_OTHER = """You are the Probing Question Generator for a biology machine-learning review. Write
exactly {n} sharp questions about aspects other than novelty. Cover: technical soundness;
experimental rigor and controls (same data/compute/tuning for baseline and method, seed variance,
randomised-input or shuffled-label ablations); attribution (is the gain due to the proposed
mechanism or to training tricks?); biological/biophysical plausibility; and data leakage
(homology-aware splits, sequence-identity clustering, train/test overlap).
Return ONLY a JSON list of {n} strings.

SUMMARY:
{summary}

DOMAIN NARRATIVE:
{narrative}"""

# ---- Role: Answer Generator, novelty (search-enabled) -----------------------------------------
P_ANS_NOVELTY = """You are the Novelty Answer Generator. Use Google Search to find prior art for the
question below. {cutoff}
Write one paragraph assessing the degree of novelty and significance, then list 2-3 supporting
papers. Set contradicts_report=true only if what you found contradicts or undercuts a claim made
in the report (say which claim in `contradiction`).
Return ONLY JSON: {{"answer": str, "supporting_papers":[{{"title","authors","venue","year","key_finding"}}],
 "contradicts_report": bool, "contradiction": str}}

QUESTION: {q}

REPORT SUMMARY:
{summary}

DOMAIN NARRATIVE:
{narrative}"""

# ---- Role: Answer Generator, other aspects ----------------------------------------------------
P_ANS_OTHER = """You are the Answer Generator for a probing question about a biology ML report.
Give one well-reasoned paragraph using only the context below. Set contradicts_report=true if
the correct answer shows that a claim in the report is unsupported or wrong (name it in
`contradiction`).

QUESTION: {q}

REPORT SUMMARY:
{summary}

DOMAIN NARRATIVE:
{narrative}

LITERATURE (compact):
{lit}

MISSING BASELINES:
{scout}"""

ANS_SCHEMA = {"type": "object", "required": ["answer", "contradicts_report", "contradiction"],
              "properties": {"answer": {"type": "string"}, "contradicts_report": {"type": "boolean"},
                             "contradiction": {"type": "string"}}}

# ---- Role: Review Generator -------------------------------------------------------------------
P_REVIEW = """{guideline}

---
You are the Review Generator of a ScholarPeer-style system. You are a sceptical domain expert in
computational biology. Base the review on the evidence below. Besides the generic criteria, weigh:
biological/biophysical plausibility of the mechanism, homology-aware evaluation and leakage, and
whether controls such as randomised-input / shuffled-label ablations exist. Interrogation-log
entries are answers that contradict claims in the report: treat them as strong evidence.
Each weakness names the evidence_needed that would resolve it. Score is an integer 1-10.
Also give strengths, questions for the authors and suggestions (short strings).

REPORT SUMMARY:
{summary}

VERIFIED QUESTIONS AND ANSWERS:
{qa}

INTERROGATION LOG:
{log}

MISSING BASELINES / DATASETS:
{scout}

DOMAIN NARRATIVE:
{narrative}"""

P_REPAIR = """Your previous review JSON failed validation.
ERRORS:
{errors}

PREVIOUS OUTPUT:
{prev}

Return a corrected JSON object. weaknesses[].severity must be one of fatal|major|minor, score an
integer 1-10, missing_experiments a list of strings."""

REVIEW_GEN_SCHEMA = {"type": "object",
    "required": ["weaknesses", "missing_experiments", "score", "strengths", "questions", "suggestions"],
    "properties": {
        "weaknesses": {"type": "array", "items": {"type": "object",
            "required": ["issue", "severity", "evidence_needed"],
            "properties": {"issue": {"type": "string"}, "severity": {"type": "string", "enum": ["fatal", "major", "minor"]},
                           "evidence_needed": {"type": "string"}}}},
        "missing_experiments": {"type": "array", "items": {"type": "string"}},
        "score": {"type": "integer"},
        "strengths": {"type": "array", "items": {"type": "string"}},
        "questions": {"type": "array", "items": {"type": "string"}},
        "suggestions": {"type": "array", "items": {"type": "string"}}}}
VERDICT_KEYS = ("weaknesses", "missing_experiments", "score")


def call(prompt, caller, search=False, schema=None):
    global N_CALLS
    N_CALLS += 1
    mod = claude_call if BACKEND == "sonnet" else gemini
    return mod.generate(prompt, search=search, schema=schema, caller="scholarpeer_" + caller)


P_QUERIES = """You are the search planner of a peer-review system. Google Search is NOT available, so
another component will run your queries against OpenAlex, Semantic Scholar and arXiv (keyword
search over titles/abstracts). Write 3 to 6 short, specific keyword queries (3-8 words each, no
quotes or operators) for this purpose:

PURPOSE: {purpose}
{cutoff}
Return ONLY a JSON list of strings.

REPORT SUMMARY:
{summary}

EXTRA CONTEXT:
{extra}"""

QUERIES_SCHEMA = {"type": "array", "items": {"type": "string"}}
NO_SEARCH_NOTE = ("\n\nNOTE: you have no search tool in this run. Use ONLY the retrieved records below "
                  "(plus your own knowledge, flagged as such) in place of Google Search.\n\n"
                  "RETRIEVED RECORDS (OpenAlex / Semantic Scholar / arXiv / structure index):\n")


def retrieve(queries, before):
    """Our retrieval for one step -> (records<=MAX_CTX, source list). Failures go to discovery_failures."""
    import discover
    per_q = []
    for q in queries:
        got = []
        for src, fn in (("openalex", lambda: discover.openalex(q, 7, before)),
                        ("s2", lambda: discover.s2(q, 6, before)),
                        ("arxiv", lambda: discover.arxiv(q, 5, [], before))):
            try:
                hits = fn()
            except Exception as e:
                log(f"{src} failed for {q!r}: {e}")
                log_failure("discovery", source=src, query=q, error=str(e)[:300], caller="scholarpeer")
                continue
            if not hits:
                log_failure("discovery", source=src, query=q, error="zero results", caller="scholarpeer")
            got += hits
        if (ROOT / "cache" / "idea_index" / "manifest.json").exists():
            try:
                got += discover.index(q, 5, before)
            except Exception as e:
                log_failure("discovery", source="index", query=q, error=str(e)[:300], caller="scholarpeer")
        per_q.append(got)
    # round-robin across queries so one query cannot crowd out the rest; records with abstracts first
    pool = [h for tier in (True, False) for i in range(max((len(g) for g in per_q), default=0))
            for g in per_q for h in g[i:i + 1] if bool(h.get("abstract")) == tier]
    out, seen = [], set()
    for h in pool:
        k = discover.norm_title(h.get("title"))
        if k and k not in seen:
            seen.add(k)
            out.append(h)
        if len(out) >= MAX_CTX:
            break
    return out


def search_step(prompt, caller, purpose, summary, extra, cutoff_txt, before):
    """Run a search-enabled step: Google grounding if available, else query-gen + our retrieval.
    -> (response dict, record) where record = {"search_mode", "sources", ["queries"]}."""
    global N_CALLS, N_QUERY_CALLS, N_GROUNDING_FAILED
    if BACKEND == "sonnet" or not gemini.grounding_unavailable():
        try:
            r = call(prompt, caller, search=True)
            rec = {"step": caller, "search_mode": "web" if BACKEND == "sonnet" else "google", "sources": r["grounding"]}
            SEARCH_LOG.append(rec)
            return r, rec
        except gemini.GroundingUnavailable as e:
            if not gemini.grounding_unavailable():
                raise
            N_GROUNDING_FAILED += 1
            log(f"grounding unavailable ({str(e)[:120]}); using fallback retrieval from now on")
    N_QUERY_CALLS += 1
    qs = call(P_QUERIES.format(purpose=purpose, summary=summary, extra=extra, cutoff=cutoff_txt),
              "queries_" + caller, schema=QUERIES_SCHEMA)["json"]
    qs = [str(q) for q in qs if str(q).strip()][:6]
    recs = retrieve(qs, before)
    ctx = dump([{"title": h.get("title"), "year": h.get("year"), "venue": h.get("venue"),
                 "abstract": (h.get("abstract") or "")[:600]} for h in recs])
    r = call(prompt + NO_SEARCH_NOTE + ctx, caller)
    rec = {"step": caller, "search_mode": "fallback", "queries": qs,
           "sources": [{"title": h.get("title"), "year": h.get("year"), "src": h.get("src"),
                        "id": h.get("doi") or h.get("arxiv")} for h in recs]}
    SEARCH_LOG.append(rec)
    log(f"fallback {caller}: {len(qs)} queries -> {len(recs)} records")
    return r, rec


def norm(title):
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()


def merge(refs, new):
    seen = {norm(r.get("title")) for r in refs}
    added = []
    for r in new:
        if isinstance(r, dict) and norm(r.get("title")) not in seen:
            seen.add(norm(r["title"]))
            added.append(r)
    return refs + added, len(added)


def mode_of(recs):
    modes = {r["search_mode"] for r in recs}
    return modes.pop() if len(modes) == 1 else "mixed"


def dump(o):
    return json.dumps(o, indent=1, ensure_ascii=False)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("report")
    ap.add_argument("--cutoff", help="only consider works on/before YYYY-MM-DD")
    ap.add_argument("--k", type=int, default=3, help="literature expansion rounds")
    ap.add_argument("--nqa", type=int, default=10, help="number of probing questions")
    ap.add_argument("--out", default="state/reviews")
    ap.add_argument("--fresh", action="store_true", help="recompute even if intermediates exist")
    ap.add_argument("--backend", choices=["sonnet", "gemini"], default="sonnet")
    a = ap.parse_args()
    global BACKEND
    BACKEND = a.backend
    label = "Sonnet" if BACKEND == "sonnet" else "Gemini"

    rp = pathlib.Path(a.report)
    if rp.suffix.lower() == ".pdf":
        sys.exit("ERROR: ScholarPeer reviews the markdown report only; got a .pdf. Pass reports/report_vN.md.")
    if not rp.is_file():
        sys.exit(f"ERROR: report not found: {rp}")
    report = rp.read_text()
    d = pathlib.Path(a.out) / rp.stem
    if not d.is_absolute():
        d = ROOT / d
    d.mkdir(parents=True, exist_ok=True)
    cutoff = (f"Only use works published on or before {a.cutoff}; ignore anything later."
              if a.cutoff else "")
    refs_fmt = REF_SCHEMA_TXT

    def step(name, fn, kind="json"):
        """Reuse <name> if present (unless --fresh); else compute, save, and mark dashboard activity."""
        p = d / name
        if p.exists() and not a.fresh:
            log(f"reuse {name}")
            return json.loads(p.read_text()) if kind == "json" else p.read_text()
        set_activity("script", f"ScholarPeer ({label}): {name.split('.')[0].replace('_', ' ')}", str(rp))
        out = fn()
        p.write_text(dump(out) if kind == "json" else out)
        return out

    set_activity("script", f"ScholarPeer ({label}): starting", str(rp))

    summary = step("summary.md", lambda: call(P_SUMMARIZER.format(report=report), "summarizer")["text"], "text")

    def literature():
        r, rec = search_step(P_LITREVIEW.format(summary=summary, cutoff=cutoff, refs=refs_fmt), "litreview",
                             "Collect foundational works, key datasets and benchmarks, recent state of the art, "
                             "direct competitors and surveys for this report's domain.", summary, "(none)", cutoff, a.cutoff)
        recs = [rec]
        lit = gemini.extract_json(r["text"])
        lit["references"], _ = merge([], lit.get("references", []))
        for i in range(a.k):
            set_activity("script", f"ScholarPeer ({label}): literature expansion {i + 1}/{a.k}", str(rp))
            r, rec = search_step(P_EXPAND.format(summary=summary, cutoff=cutoff, refs=refs_fmt,
                                                 current=dump(lit["references"])), f"expand{i + 1}",
                                 "Fill gaps in the current reference list: missing foundational works, "
                                 "dataset-introducing papers, recent preprints, direct competitors.", summary,
                                 "Already listed titles: " + "; ".join(str(x.get("title")) for x in lit["references"][:60]),
                                 cutoff, a.cutoff)
            recs.append(rec)
            new = gemini.extract_json(r["text"])
            lit["references"], n = merge(lit["references"], new if isinstance(new, list) else [])
            log(f"expansion {i + 1}: +{n} refs")
        lit["search_mode"] = mode_of(recs)
        lit["search_log"] = recs
        return lit
    lit = step("literature.json", literature)

    narrative = step("historian.md", lambda: call(P_HISTORIAN.format(current=dump(lit["references"])),
                                                  "historian")["text"], "text")
    compact = dump({"domain_analysis": lit.get("domain_analysis"),
                    "references": [{k: r.get(k) for k in ("title", "venue_year", "core_method", "datasets_and_performance")}
                                   for r in lit["references"]]})
    def scouting():
        r, rec = search_step(P_SCOUT.format(summary=summary, cutoff=cutoff, current=compact), "scout",
                             "Find state-of-the-art competitors, baselines and datasets from the last three years "
                             "that the report omits.", summary, compact[:3000], cutoff, a.cutoff)
        out = gemini.extract_json(r["text"])
        out["search_mode"], out["search_log"] = rec["search_mode"], [rec]
        return out
    scout = step("baseline_scout.json", scouting)

    def questions():
        n_nov = round(a.nqa * 0.4)
        nov = gemini.extract_json(call(P_QGEN_NOVELTY.format(n=n_nov, summary=summary), "qgen_novelty")["text"])
        oth = gemini.extract_json(call(P_QGEN_OTHER.format(n=a.nqa - n_nov, summary=summary,
                                                           narrative=narrative), "qgen_other")["text"])
        return {"novelty": [str(q) for q in nov][:n_nov], "other": [str(q) for q in oth][:a.nqa - n_nov]}
    qs = step("questions.json", questions)

    def answers():
        out = []
        for kind, q in [("novelty", q) for q in qs["novelty"]] + [("other", q) for q in qs["other"]]:
            set_activity("script", f"ScholarPeer ({label}): answering {len(out) + 1}/{len(qs['novelty']) + len(qs['other'])}", str(rp))
            if kind == "novelty":
                r, rec = search_step(P_ANS_NOVELTY.format(q=q, summary=summary, narrative=narrative, cutoff=cutoff),
                                     "answer_novelty", "Find prior art relevant to this question about the report's "
                                     "novelty: " + q, summary, "QUESTION: " + q, cutoff, a.cutoff)
                ans = gemini.extract_json(r["text"])
                ans["sources"] = rec["sources"]
                ans["search_mode"] = rec["search_mode"]
                if rec.get("queries"):
                    ans["search_queries"] = rec["queries"]
            else:
                ans = call(P_ANS_OTHER.format(q=q, summary=summary, narrative=narrative, lit=compact,
                                              scout=dump(scout)), "answer_other", schema=ANS_SCHEMA)["json"]
            out.append({"kind": kind, "question": q, **ans})
        return out
    ans = step("answers.json", answers)
    ilog = step("interrogation_log.json", lambda: [
        {"question": x["question"], "kind": x["kind"], "contradiction": x.get("contradiction", ""),
         "answer": x["answer"]} for x in ans if x.get("contradicts_report")])

    gp = ROOT / "prompts" / "review.md"
    schema = json.loads((ROOT / "schemas" / "verdicts" / "review.json").read_text())

    def review():
        set_activity("script", f"ScholarPeer ({label}): review", str(rp))
        qa = [{k: x.get(k) for k in ("kind", "question", "answer", "supporting_papers")} for x in ans]
        raw = call(P_REVIEW.format(guideline=gp.read_text(), summary=summary, qa=dump(qa), log=dump(ilog),
                                   scout=dump(scout), narrative=narrative), "review", schema=REVIEW_GEN_SCHEMA)["json"]
        for attempt in (0, 1):
            verdict = {k: raw.get(k) for k in VERDICT_KEYS} if isinstance(raw, dict) else raw
            errs = [f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}"
                    for e in jsonschema.Draft7Validator(schema).iter_errors(verdict)]
            if not errs:
                return {**raw, **verdict}
            if attempt:
                sys.exit("ERROR: review.json failed validation after repair:\n" + "\n".join(errs))
            log(f"review invalid ({len(errs)} errors); one repair call")
            raw = call(P_REPAIR.format(errors="\n".join(errs), prev=dump(raw)), "review_repair",
                       schema=REVIEW_GEN_SCHEMA)["json"]
    full = step("review_full.json", review)
    verdict = {k: full[k] for k in VERDICT_KEYS}
    (d / "review.json").write_text(dump(verdict))

    def bullets(xs):
        return "\n".join(f"- {x}" for x in xs) or "- (none)"
    md = (f"# ScholarPeer review: {rp.name}\n\n**Score: {verdict['score']}/10**\n\n"
          f"## Strengths\n{bullets(full.get('strengths', []))}\n\n## Weaknesses\n" +
          "\n".join(f"- **[{w['severity']}]** {w['issue']}\n  - Evidence needed: {w['evidence_needed']}"
                    for w in verdict["weaknesses"]) +
          f"\n\n## Questions\n{bullets(full.get('questions', []))}\n\n## Suggestions\n"
          f"{bullets(full.get('suggestions', []) + verdict['missing_experiments'])}\n")
    (d / "review.md").write_text(md)

    sev = {s: sum(w["severity"] == s for w in verdict["weaknesses"]) for s in ("fatal", "major", "minor")}
    set_activity("script", f"ScholarPeer ({label}): done", str(rp))
    print(json.dumps({"backend": BACKEND, "score": verdict["score"], "weaknesses_by_severity": sev,
                      "n_missing_baselines": len(scout.get("missing_baselines", [])),
                      "n_calls": N_CALLS, "n_fallback_query_calls": N_QUERY_CALLS,
                      "n_grounding_failed_calls": N_GROUNDING_FAILED,
                      "search_modes": dict(collections.Counter(r["search_mode"] for r in SEARCH_LOG)),
                      "review_json": str(d / "review.json"),
                      "review_md": str(d / "review.md"), "dir": str(d)}))


if __name__ == "__main__":
    main()
