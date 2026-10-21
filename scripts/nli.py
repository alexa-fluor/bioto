"""
The local NLI classifier, loaded once per process. It sees only (premise, hypothesis):
no provenance, no idea, no pipeline context. It cannot write, so it cannot argue.

Labels come from the model's own config, never from an assumed index order.
"""
import os
from common import ROOT

MODEL_ID = os.getenv("NLI_MODEL", "MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli")
MAX_TOKENS = 512
os.environ.setdefault("HF_HOME", str(ROOT / "cache" / "hf"))

_tok = _model = _idx = None


def load():
    global _tok, _model, _idx
    if _model is not None:
        return
    import torch
    from transformers import AutoTokenizer, AutoModelForSequenceClassification
    _tok = AutoTokenizer.from_pretrained(MODEL_ID, local_files_only=True)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    _model = AutoModelForSequenceClassification.from_pretrained(
        MODEL_ID, local_files_only=True,
        dtype=torch.float16 if dev == "cuda" else torch.float32).to(dev).eval()
    id2 = {int(k): v.lower() for k, v in _model.config.id2label.items()}
    _idx = {name: next(i for i, v in id2.items() if v.startswith(name))
            for name in ("entailment", "neutral", "contradiction")}


def n_tokens(premise, hypothesis):
    load()
    return len(_tok(premise, hypothesis)["input_ids"])


def score(pairs, batch_size=8):
    """pairs: [(premise, hypothesis)] -> [{"entailment": p, "neutral": p, "contradiction": p}]
    Raises on >512 tokens rather than truncating: a truncated premise may have lost
    exactly the sentence that made the claim true or false."""
    import torch
    load()
    for p, h in pairs:
        n = n_tokens(p, h)
        if n > MAX_TOKENS:
            raise ValueError(f"pair is {n} tokens (> {MAX_TOKENS}); shorten the span")
    out = []
    for i in range(0, len(pairs), batch_size):
        chunk = pairs[i:i + batch_size]
        enc = _tok([p for p, _ in chunk], [h for _, h in chunk], return_tensors="pt",
                   padding=True, truncation=False).to(_model.device)
        with torch.no_grad():
            probs = torch.softmax(_model(**enc).logits.float(), dim=-1).cpu().tolist()
        for pr in probs:
            out.append({k: round(pr[j], 4) for k, j in _idx.items()})
    return out
