"""Canned Gemini responder for scholarpeer.py tests. Selected via GEMINI_MOCK=<this file>.
respond(caller, prompt, **kw) -> str; `caller` is "scholarpeer_<step>" as tagged by the script."""
import json, os

_review_calls = {"n": 0}


def _ref(title, **kw):
    return {"title": title, "venue_year": "NeurIPS 2023", "authors": "A. Author et al.",
            "is_foundational": False, "is_sota_candidate": True, "is_dataset": False, "is_survey": False,
            "core_method": "graph/PLM ddG regression", "datasets_and_performance": "S669 Pearson 0.50",
            "known_limitations": "weak on unseen folds", **kw}


def respond(caller, prompt, **kw):
    step = caller.replace("scholarpeer_", "")
    if kw.get("search") and os.getenv("MOCK_NO_GROUNDING") == "1":
        import gemini  # scripts/ is on sys.path when run through scholarpeer.py
        raise gemini.GroundingUnavailable("mock: grounding quota exhausted")
    if step.startswith("queries_"):  # fallback query-generation call (JSON mode -> list of strings)
        return json.dumps(["protein stability ddG prediction benchmark", "pairwise attention bias structure transformer",
                           "ThermoMPNN stability prediction", "mega-scale protein stability dataset"])
    if step == "summarizer":
        return "CoopStab adds a learned pairwise bias to attention over ProtT5 embeddings for ddG. S669 Pearson 0.53 vs 0.46; 1-seed baseline; random split."
    if step == "litreview":
        return "```json\n" + json.dumps({"domain_analysis": {"broad_domain": "Protein ML", "sub_field": "ddG prediction",
            "common_datasets": ["S669", "Megascale"], "standard_metrics": ["Pearson", "RMSE"]},
            "references": [_ref("ThermoMPNN"), _ref("Mega-scale protein stability", is_dataset=True, is_sota_candidate=False)]}) + "\n```"
    if step.startswith("expand"):
        i = int(step[6:])
        return json.dumps([_ref(f"Stability Oracle {i}"), _ref("ThermoMPNN")])  # duplicate is deduped
    if step == "historian":
        return "## Domain history\nFrom energy functions to PLMs.\n## Open problems\nGeneralisation to unseen folds.\n## Significance criteria\nHomology-aware gains over strong baselines."
    if step == "scout":
        return json.dumps({"missing_baselines": [{"name": "ThermoMPNN", "reference": "Dieckhaus 2024", "reason": "SOTA on S669"}],
                           "missing_datasets": [{"name": "ProteinGym", "reference": "Notin 2023", "reason": "broader generalisation"}]})
    if step == "qgen_novelty":
        return json.dumps(["Has a learned pairwise attention bias been used for ddG?", "Is cooperativity modelling prior art?",
                           "Do structure-biased attention heads exist for stability?", "Who reported gains from distance-biased attention on S669?"])
    if step == "qgen_other":
        return json.dumps([f"Probing question {i}?" for i in range(1, 7)])
    if step == "answer_novelty":
        return json.dumps({"answer": "Distance-biased attention is known (e.g. Evoformer); novelty is limited.",
                           "supporting_papers": [{"title": "AlphaFold2", "authors": "Jumper et al.", "venue": "Nature", "year": 2021, "key_finding": "pair bias in attention"}],
                           "contradicts_report": "Evoformer" in prompt or "Is cooperativity" in prompt, "contradiction": "Claim 1 novelty overstated"})
    if step == "answer_other":
        bad = "Probing question 1?" in prompt
        return json.dumps({"answer": "The random split by mutation leaks homologs; no randomised control.",
                           "contradicts_report": bad, "contradiction": "Claim 3 generalisation unsupported" if bad else ""})
    if step in ("review", "review_repair"):
        _review_calls["n"] += 1
        extras = {"strengths": ["Clear ablation of the bias"], "questions": ["Results under homology-clustered splits?"],
                  "suggestions": ["Add ThermoMPNN"]}
        if step == "review":  # deliberately invalid: bad severity, score out of range, missing field
            return json.dumps({"weaknesses": [{"issue": "Leakage", "severity": "critical", "evidence_needed": "x"}],
                               "score": 11, **extras})
        return json.dumps({"weaknesses": [
            {"issue": "Random split leaks homologs", "severity": "fatal", "evidence_needed": "Re-run with <30% identity clusters"},
            {"issue": "Baseline single seed, untuned", "severity": "major", "evidence_needed": "Equal tuning, 3+ seeds"},
            {"issue": "No randomised-distance control", "severity": "major", "evidence_needed": "Shuffled distance matrix ablation"}],
            "missing_experiments": ["ThermoMPNN comparison", "Shuffled-coupling ablation"], "score": 4, **extras})
    raise ValueError("unknown step " + caller)
