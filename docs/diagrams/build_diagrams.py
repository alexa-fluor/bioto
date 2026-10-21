#!/usr/bin/env python
"""
Generates the architecture diagrams as standalone SVG files (no dependencies).

  python docs/diagrams/build_diagrams.py            writes docs/diagrams/*.svg (README sheets)
                                                    and docs/diagrams/wiki/*.svg (team-wiki palette)
  python docs/diagrams/render_png.sh                optional: PNG copies (macOS Quick Look)

Why a script: every figure shares one visual system (palette, type, arrow style) and the
generator refuses to emit a box whose text does not fit, so a wording change cannot silently
produce a clipped label. Edit the coordinates in a figure function, rerun, commit both.

One figure, one claim: each title states what the picture shows.
"""
import pathlib

OUT = pathlib.Path(__file__).resolve().parent
THEMES = {
    "google": dict(  # standalone sheets for the README: white ground, Google-paper colours
        font="'Google Sans','Product Sans',Roboto,'Helvetica Neue',Arial,sans-serif",
        ink="#202124", muted="#5F6368", bg="#FFFFFF", panel_fill="#FAFBFC", label_bg="#FFFFFF", chrome=True,
        pal={  # fill, stroke, title text, sub text
            "blue":   ("#E8F0FE", "#4285F4", "#174EA6", "#5F6368"),
            "green":  ("#E6F4EA", "#34A853", "#0D652D", "#5F6368"),
            "yellow": ("#FEF7E0", "#F9AB00", "#7A4B00", "#5F6368"),
            "red":    ("#FCE8E6", "#EA4335", "#A50E0E", "#5F6368"),
            "purple": ("#F3E8FD", "#A142F4", "#681DA8", "#5F6368"),
            "gray":   ("#F1F3F4", "#9AA0A6", "#3C4043", "#5F6368")},
        arrow={"ink": "#5F6368", "blue": "#4285F4", "green": "#34A853", "red": "#EA4335",
               "yellow": "#F9AB00", "purple": "#A142F4"}),
    "wiki": dict(    # the team wiki's own palette and ink; transparent, sits straight on a light band
        font="Inter,'Noto Sans','Segoe UI',system-ui,sans-serif",
        ink="#17322b", muted="#4f6a62", bg="none", panel_fill="rgba(255,255,255,.38)",
        label_bg="var(--fig-bg,#eef5f1)", chrome=False,
        pal={
            "blue":   ("#eef5f1", "#1d715f", "#0f4a3f", "#4f6a62"),
            "green":  ("#b7d6c4", "#0f4a3f", "#0b3029", "#2c4d44"),
            "yellow": ("#fff8cf", "#d08a2c", "#6b4a10", "#7a6a3a"),
            "red":    ("#f3ddd4", "#8b4a36", "#6e3a2a", "#8b4a36"),
            "purple": ("#0f4a3f", "#0b3029", "#fff8cf", "#b0cfc3"),
            "gray":   ("#f6efdf", "#8a8a78", "#17322b", "#4f6a62")},
        arrow={"ink": "#2c4d44", "blue": "#1d715f", "green": "#0f4a3f", "red": "#8b4a36",
               "yellow": "#d08a2c", "purple": "#1d715f"}),
}
T = THEMES["google"]
PAL = T["pal"]; ARROW = T["arrow"]; FONT = T["font"]; INK = T["ink"]; MUTED = T["muted"]; BG = T["bg"]
OUTDIR = OUT


def use_theme(name):
    global T, PAL, ARROW, FONT, INK, MUTED, BG, OUTDIR
    T = THEMES[name]
    PAL, ARROW, FONT, INK, MUTED, BG = T["pal"], T["arrow"], T["font"], T["ink"], T["muted"], T["bg"]
    OUTDIR = OUT if name == "google" else OUT / name
    OUTDIR.mkdir(exist_ok=True)


def esc(t):
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class Fig:
    def __init__(self, name, w, h, title, subtitle):
        self.name, self.w, self.h = name, w, h
        self.title = title
        self.subtitle = subtitle
        self.parts = []
        self.back = []

    # ---------------------------------------------------------------- text
    def _fit(self, lines, size, width, bold, what):
        k = 0.60 if bold else 0.55
        for ln in lines:
            if len(ln) * size * k > width - 14:
                raise SystemExit(f"[{self.name}] text too wide for its box ({what}): {ln!r}")

    def text(self, x, y, s, size=12, color=None, bold=False, anchor="middle", rot=None, italic=False):
        color = color or INK
        tr = f' transform="rotate({rot} {x} {y})"' if rot else ""
        st = ' font-style="italic"' if italic else ""
        self.parts.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" text-anchor="{anchor}"'
                          f' font-weight="{600 if bold else 400}"{st}{tr}>{esc(s)}</text>')

    def label(self, x, y, s, rot=None, color=None):
        color = color or MUTED
        w = len(s) * 6.0 + 10
        tr = f' transform="rotate({rot} {x} {y})"' if rot else ""
        self.parts.append(f'<g{tr}><rect x="{x - w / 2:.1f}" y="{y - 10}" width="{w:.1f}" height="18" rx="4" fill="{T["label_bg"]}"/>'
                          f'<text x="{x}" y="{y + 3}" font-size="11" fill="{color}" text-anchor="middle">{esc(s)}</text></g>')

    # ---------------------------------------------------------------- shapes
    def panel(self, x, y, w, h, title, c="gray"):
        stroke = PAL[c][1]
        self.back.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="{T["panel_fill"]}" stroke="{stroke}"'
                         f' stroke-width="1.2" stroke-dasharray="5 4"/>')
        self.back.append(f'<text x="{x + 16}" y="{y + 22}" font-size="11" font-weight="600" letter-spacing="1.1"'
                         f' fill="{PAL[c][2]}">{esc(title.upper())}</text>')

    def box(self, x, y, w, h, title, sub="", c="blue", dashed=False, size=13):
        fill, stroke, tc, subc = PAL[c]
        tl, sl = title.split("\n"), (sub.split("\n") if sub else [])
        self._fit(tl, size, w, True, "title")
        self._fit(sl, 11, w, False, "sub")
        dash = ' stroke-dasharray="5 3"' if dashed else ""
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{fill}" stroke="{stroke}"'
                          f' stroke-width="1.5"{dash}/>')
        n = len(tl) + len(sl)
        lh_t, lh_s = size + 3, 15
        total = len(tl) * lh_t + len(sl) * lh_s
        y0 = y + (h - total) / 2 + size - 2
        for i, ln in enumerate(tl):
            self.text(x + w / 2, y0 + i * lh_t, ln, size, tc, True)
        for i, ln in enumerate(sl):
            self.text(x + w / 2, y0 + len(tl) * lh_t + i * lh_s + 1, ln, 11, subc)
        return dict(l=(x, y + h / 2), r=(x + w, y + h / 2), t=(x + w / 2, y), b=(x + w / 2, y + h),
                    cx=x + w / 2, cy=y + h / 2, x=x, y=y, w=w, h=h)

    def diamond(self, cx, cy, w, h, line1, line2="", c="yellow"):
        fill, stroke, tc, _ = PAL[c]
        self._fit([line1] + ([line2] if line2 else []), 11, w * 0.62, True, "diamond")
        pts = f"{cx},{cy - h / 2} {cx + w / 2},{cy} {cx},{cy + h / 2} {cx - w / 2},{cy}"
        self.parts.append(f'<polygon points="{pts}" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>')
        if line2:
            self.text(cx, cy - 2, line1, 11, tc, True)
            self.text(cx, cy + 12, line2, 11, tc, True)
        else:
            self.text(cx, cy + 4, line1, 11, tc, True)
        return dict(l=(cx - w / 2, cy), r=(cx + w / 2, cy), t=(cx, cy - h / 2), b=(cx, cy + h / 2), cx=cx, cy=cy)

    def badge(self, x, y, n, c="blue"):
        self.parts.append(f'<circle cx="{x}" cy="{y}" r="11" fill="{PAL[c][1]}"/>')
        self.text(x, y + 4, str(n), 11.5, "#FFFFFF", True)

    def chip(self, x, y, w, text, c="green"):
        fill, stroke, tc, _ = PAL[c]
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="24" rx="12" fill="{fill}" stroke="{stroke}"/>')
        self.text(x + w / 2, y + 16, text, 11, tc, True)

    def arrow(self, pts, label=None, at=0, c="ink", dashed=False, lrot=None, off=(0, 0)):
        col = ARROW[c]
        d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        self.parts.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="1.6" stroke-linejoin="round"'
                          f' marker-end="url(#a-{c})"{dash}/>')
        if label:
            (x1, y1), (x2, y2) = pts[at], pts[at + 1]
            self.label((x1 + x2) / 2 + off[0], (y1 + y2) / 2 + off[1], label, rot=lrot, color=MUTED)

    # ---------------------------------------------------------------- output
    def save(self):
        defs = "".join(
            f'<marker id="a-{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse">'
            f'<path d="M0,1 L9,5 L0,9 z" fill="{v}"/></marker>' for k, v in ARROW.items())
        chrome = T["chrome"]
        top = 0 if chrome else 92          # the wiki page supplies the heading; crop the title strip
        h = self.h - top
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 {top} {self.w} {h}" width="{self.w}" height="{h}"'
                f' font-family="{FONT}" role="img" aria-label="{esc(self.title)}">'
                f'<title>{esc(self.title)}</title><defs>{defs}</defs>')
        if chrome:
            head += (f'<rect width="{self.w}" height="{self.h}" fill="{BG}"/>'
                     f'<text x="40" y="46" font-size="21" font-weight="600" fill="{INK}">{esc(self.title)}</text>'
                     f'<text x="40" y="70" font-size="13" fill="{MUTED}">{esc(self.subtitle)}</text>')
        (OUTDIR / f"{self.name}.svg").write_text(head + "".join(self.back) + "".join(self.parts) + "</svg>\n")
        print("wrote", OUTDIR.name + "/" + self.name + ".svg" if OUTDIR != OUT else self.name + ".svg")


# ====================================================================== 1. control plane
def fig_control():
    f = Fig("01-control-plane", 1280, 720,
            "Every step runs in a brand-new session; everything durable lives on disk",
            "Nothing holds context between steps, so a run can be stopped, resumed and audited at any point.")
    f.panel(40, 100, 250, 330, "Unattended · zero tokens", "gray")
    f.panel(330, 100, 330, 330, "One fresh session per step", "blue")
    f.panel(700, 100, 300, 430, "Delegates · each in its own session", "purple")
    f.panel(1040, 100, 200, 430, "You", "yellow")
    f.panel(40, 575, 1200, 110, "state/ · the only durable memory", "green")

    sup = f.box(60, 140, 210, 70, "supervise.sh", "keeps the driver alive", "gray")
    drv = f.box(60, 300, 210, 70, "driver.sh", "one step = one fresh session", "gray")
    f.arrow([sup["b"], drv["t"]], "restarts if down")

    cfg = f.box(350, 140, 290, 66, "effort.json · models.json", "choose model + effort for this step", "blue")
    orc = f.box(350, 250, 290, 90, "Opus 5 orchestrator", "claude -p · does ONE step\nthen exits", "blue")
    f.arrow([cfg["b"], orc["t"]], "model, effort")
    f.arrow([drv["r"], (310, drv["r"][1]), (310, orc["l"][1]), orc["l"]], "launches", at=0, off=(0, -12))

    cdx = f.box(720, 140, 260, 66, "Codex", "all code · paper reading · claim judging", "purple")
    mx = f.box(720, 234, 260, 66, "max_call.sh", "Opus 5 at max effort · 3 big verdicts", "purple")
    sp = f.box(720, 328, 260, 66, "ScholarPeer · Sonnet 5.5", "peer review with web search", "purple")
    rn = f.box(720, 422, 260, 66, "runner.sh", "validates job files, runs experiments", "purple")
    spine_x = 680
    f.arrow([orc["r"], (spine_x, orc["r"][1]), (spine_x, cdx["l"][1]), cdx["l"]], "delegates", at=0, off=(-3, -12))
    f.arrow([(spine_x, orc["r"][1]), (spine_x, mx["l"][1]), mx["l"]])
    f.arrow([(spine_x, orc["r"][1]), (spine_x, sp["l"][1]), sp["l"]])
    f.arrow([(spine_x, orc["r"][1]), (spine_x, rn["l"][1]), rn["l"]])

    g1 = f.box(1060, 140, 160, 76, "needs_human/", "the question and\nhow to answer it", "yellow")
    g2 = f.box(1060, 262, 160, 76, "verdicts/", "your answer, then\n./bioto resume", "yellow")
    f.arrow([g1["b"], g2["t"]], "you decide")
    f.text(1140, 380, "Opens after 2 failed steps,", 11, MUTED)
    f.text(1140, 396, "a biosafety trigger, or a", 11, MUTED)
    f.text(1140, 412, "contradicted claim.", 11, MUTED)

    st = [("STATE.json", 70), ("artifacts/", 285), ("verdicts/", 480), ("needs_human/", 670), ("usage.jsonl", 880), ("history.jsonl", 1060)]
    for name, x in st:
        f.box(x, 606, 150, 46, name, "", "green", size=12)
    f.arrow([(drv["cx"], drv["b"][1]), (drv["cx"], 575)], "reads ~500-token brief", c="green", off=(54, 40))
    f.arrow([(orc["cx"], orc["b"][1]), (orc["cx"], 575)], "writes its result, sets next_action", c="green", off=(0, 64))
    f.arrow([(rn["cx"], rn["b"][1]), (rn["cx"], 575)], "registers the real pid", c="green", off=(0, 20))
    f.arrow([(1140, 575), (1140, 530)], "gate opens", c="yellow", off=(36, 0))
    f.save()


# ====================================================================== 2. research loop
def fig_loop():
    f = Fig("02-research-loop", 1400, 640,
            "Every stage has one shape: a critic accepts, refines within a budget, or prunes",
            "The orchestrator owns the control flow; each agent answers a single question. Loop-backs are bounded.")
    s0 = f.box(40, 230, 150, 110, "0 · Setup", "baseline reproduced\nprotocol locked", "green")

    f.panel(230, 110, 330, 400, "3.1 · Generate", "blue")
    a1 = f.box(250, 150, 290, 52, "Mine literature", "cross-field queries", "blue")
    a2 = f.box(250, 232, 290, 52, "Extract limitations", "up to 16 rounds", "blue")
    a3 = f.box(250, 314, 290, 52, "Seed ideas + novelty critic", "N = 10 seeds", "blue")
    a4 = f.box(250, 396, 290, 64, "Human gate", "biophysical plausibility", "yellow")
    f.arrow([a1["b"], a2["t"]]); f.arrow([a2["b"], a3["t"]]); f.arrow([a3["b"], a4["t"]])
    f.arrow([s0["r"], (210, s0["r"][1]), (210, a1["l"][1]), a1["l"]])

    f.panel(600, 110, 330, 400, "3.2 / 3.3 · Evaluate + refine", "purple")
    b1 = f.box(620, 150, 290, 70, "ACoder, per idea", "subset critic → full-set critic", "purple")
    b2 = f.box(620, 262, 290, 70, "Evolver", "reads ALL traces, good and bad", "purple")
    b3 = f.box(620, 374, 290, 70, "Selector", "chooses h_best", "purple")
    f.arrow([b1["b"], b2["t"]]); f.arrow([b2["b"], b3["t"]])
    f.arrow([(910, b2["cy"]), (921, b2["cy"]), (921, b1["cy"]), (910, b1["cy"])], "max 4 rounds", c="purple", at=1, lrot=-90, off=(-1, 0))
    f.arrow([a4["r"], (580, a4["r"][1]), (580, b1["cy"]), b1["l"]])

    f.panel(970, 110, 390, 400, "3.4 – 3.6 · Attribute, review, finish", "red")
    c1 = f.box(990, 150, 300, 60, "3.4 Ablation critic", "attribution AND pruning", "red")
    c2 = f.box(990, 232, 300, 60, "3.5 Report + ScholarPeer", "score below 8 → rebuttal", "red")
    c3 = f.box(990, 314, 300, 60, "3.6 Meta-review", "accept, or refine once", "red")
    c4 = f.box(990, 396, 300, 64, "Audits I1–I4", "scores · protocol · refs · method-code", "green")
    f.arrow([c1["b"], c2["t"]]); f.arrow([c2["b"], c3["t"]]); f.arrow([c3["b"], c4["t"]], "Accept", c="green", off=(26, 0))
    f.arrow([b3["r"], (950, b3["r"][1]), (950, c1["l"][1]), c1["l"]])
    f.arrow([c3["r"], (1332, c3["r"][1]), (1332, c1["r"][1]), c1["r"]], "refine → re-run 3.4 / 3.5",
            c="red", at=1, lrot=-90, off=(0, 0))

    f.text(700, 560, "Every critic returns exactly one of:", 12, MUTED)
    f.chip(480, 574, 110, "accept", "green"); f.chip(610, 574, 110, "refine (bounded)", "yellow"); f.chip(740, 574, 110, "prune", "red")
    f.text(700, 622, "Without the 3.6 loop-back, a refinement would ship the superseded idea's attribution verdict.", 11.5, MUTED, italic=True)
    f.save()


# ====================================================================== 3. evidence path
def fig_evidence():
    f = Fig("03-evidence-path", 1360, 740,
            "A claim is shown only if its quote exists verbatim and a different model agrees; numbers never touch a model",
            "Two independent guarantees, because a prompt-level rule is not a guarantee once an agent has a shell.")
    f.panel(40, 100, 1280, 330, "Stage V · no claim without verified evidence", "blue")
    f.panel(40, 460, 1280, 250, "Numbers never pass through a language model", "green")

    c = f.box(70, 150, 150, 70, "Claim + DOI", "written by Opus", "blue")
    ing = f.box(260, 150, 210, 70, "ingest.py", "arXiv · EuropePMC · Unpaywall\nCrossref · Wiley · browser", "blue")
    md = f.box(510, 150, 190, 70, "paper.md + tables", "raw PDF stays in source/", "blue")
    qt = f.box(740, 150, 160, 70, "Codex quotes", "one span from the text", "purple")
    vb = f.diamond(1010, 185, 180, 96, "verbatim in", "the paper?", "yellow")
    f.arrow([c["r"], ing["l"]]); f.arrow([ing["r"], md["l"]]); f.arrow([md["r"], qt["l"]]); f.arrow([qt["r"], vb["l"]])
    st = f.box(1140, 160, 150, 50, "struck", "fabricated quote", "red")
    f.arrow([vb["r"], st["l"]], "no", c="red", off=(0, -12))

    jd = f.box(900, 262, 220, 76, "judge.py", "Codex, fresh session\nsees ONLY span + claim", "purple")
    f.arrow([vb["b"], jd["t"]], "yes", c="green", off=(14, 0))
    sx = 850
    ok = f.box(560, 250, 250, 44, "supported → usable", "", "green", size=12.5)
    ns = f.box(560, 304, 250, 44, "not addressed → struck", "", "red", size=12.5)
    hm = f.box(560, 358, 250, 44, "contradicted → you see it", "", "yellow", size=12.5)
    f.arrow([jd["l"], (sx, jd["l"][1]), (sx, ok["cy"]), ok["r"]], c="green")
    f.arrow([(sx, jd["l"][1]), (sx, ns["cy"]), ns["r"]], c="red")
    f.arrow([(sx, jd["l"][1]), (sx, hm["cy"]), hm["r"]], c="yellow")
    f.text(70, 296, "The writer never judges: the judge is a different", 11.5, MUTED, anchor="start")
    f.text(70, 312, "model family, measured on 375 expert-labelled", 11.5, MUTED, anchor="start")
    f.text(70, 328, "SciFact pairs (supported precision 1.00).", 11.5, MUTED, anchor="start")

    rs = f.box(70, 505, 190, 70, "results.json", "written by the\nexperiment script", "green")
    cr = f.box(330, 505, 230, 70, "compare_results.py", "gate · vs-published\nwin / tie / loss", "green")
    cx = f.box(630, 505, 220, 70, "The critic reads this", "never a log, never a\nmodel's summary", "green")
    f.arrow([rs["r"], cr["l"]], "numbers"); f.arrow([cr["r"], cx["l"]], "verdict")
    lk = f.box(930, 505, 190, 70, "protocol_lock.py", "sha256 of eval code,\ndata, problem.json", "gray")
    lg = f.box(1150, 505, 140, 70, "leakage_split.py", "MMseqs2 audit", "gray")
    f.arrow([lk["l"], cx["r"]], "every run", off=(0, -14))
    f.arrow([lg["b"], (lg["cx"], 640), (cx["cx"], 640), cx["b"]], "published splits are audited too", at=1, off=(0, 0))
    f.text(70, 690, "A hash blocks what a prompt cannot: editing how the evaluator displays results while the model is untouched.", 11.5, MUTED, anchor="start", italic=True)
    f.save()


# ====================================================================== 4. tool registry
def fig_tools():
    f = Fig("04-dynamic-tools", 1360, 640,
            "Any free tool can join the action space, but only after it passes four gates",
            "Tools are discovered on demand and never preloaded; a tool that cannot prove itself on a known answer is refused.")
    need = f.box(40, 250, 150, 64, "An idea needs\ntool T", "", "blue")
    srch = f.box(230, 250, 170, 64, "registry.py search", "~10 tokens per tool", "blue")
    d1 = f.diamond(490, 282, 150, 96, "registered?", "", "yellow")
    f.arrow([need["r"], srch["l"]]); f.arrow([srch["r"], d1["l"]])

    inv = f.box(580, 110, 220, 70, "registry.py invoke", "every run → history.jsonl", "green")
    qr = f.box(880, 115, 220, 60, "quarantined", "after 2 failures in a row", "red")
    f.arrow([d1["t"], (490, 145), inv["l"]], "yes", c="green", at=0, off=(-14, 0))
    f.arrow([inv["r"], qr["l"]], "fails twice", c="red", off=(0, -13))

    cat = f.box(580, 250, 220, 64, "tool_catcher.py", "bio.tools · HuggingFace\nGitHub · bioconda", "blue")
    f.arrow([d1["r"], cat["l"]], "no", off=(-4, -14))
    pick = f.box(840, 250, 120, 64, "Opus picks", "", "blue")
    f.arrow([cat["r"], pick["l"]])

    g1 = f.diamond(1050, 282, 152, 104, "1 · Free?", "open licence", "yellow")
    g2 = f.diamond(1232, 282, 152, 104, "2 · Fits?", "GPU or CPU", "yellow")
    f.arrow([pick["r"], g1["l"]]); f.arrow([g1["r"], g2["l"]], "yes", c="green", off=(0, -12))
    f.chip(1002, 200, 96, "new gate", "red")

    inf = f.box(960, 390, 320, 64, "status: infeasible", "reason recorded in BACKLOG.md", "red")
    f.arrow([g1["b"], (g1["cx"], inf["y"])], "paid or restricted", c="red", off=(-60, 0))
    f.arrow([g2["b"], (g2["cx"], inf["y"])], "too big", c="red", off=(26, 0))

    adp = f.box(580, 490, 250, 76, "tool_add.md → Codex", "3 · isolated env + adapter\nfixture with a KNOWN answer", "purple")
    reg = f.box(300, 490, 220, 76, "registry.py add", "4 · re-runs the fixture\nrefuses on failure", "green")
    f.arrow([g2["r"], (1300, g2["r"][1]), (1300, 528), adp["r"]], "yes", c="green", at=0, off=(0, 0))
    f.arrow([adp["l"], reg["r"]], "adapter + fixture")
    f.arrow([reg["l"], (22, reg["l"][1]), (22, 145), inv["l"]], "registered: now invokable", c="green", at=1, lrot=-90)
    f.text(40, 612, "Gate 4 is the fixture rule: shape checks are not validation, so a known-correct answer is mandatory.", 11.5, MUTED, anchor="start", italic=True)
    f.save()


# ====================================================================== 5. journey
def fig_journey():
    f = Fig("05-researcher-journey", 1360, 560,
            "A biologist never edits a settings file: one browser form replaces three hand-written ones",
            "Same install, same run. The only change is where the configuration comes from.")
    f.panel(40, 100, 1280, 160, "Before · configuration by hand", "red")
    steps = [("git clone", "get the code", "gray"), ("./install.sh", "environment + packages", "gray"),
             ("edit .env", "17 lines of keys", "red"), ("write problem.json", "a JSON file", "red"),
             ("write STEER.md", "the brief", "red"), ("./bioto run", "first run", "gray")]
    prev = None
    for i, (t, s, c) in enumerate(steps):
        b = f.box(70 + i * 205, 150, 170, 74, t, s, c)
        if prev:
            f.arrow([prev["r"], b["l"]])
        prev = b

    f.panel(40, 290, 1280, 240, "Now · configuration by form", "green")
    a1 = f.box(70, 340, 150, 74, "git clone", "get the code", "gray")
    a2 = f.box(260, 340, 190, 74, "./install.sh", "environment + packages", "gray")
    a3 = f.box(490, 340, 200, 74, "./bioto setup", "opens in your browser", "green")
    a4 = f.box(1010, 340, 140, 74, "./bioto check", "is it ready?", "gray")
    a5 = f.box(1190, 340, 110, 74, "./bioto run", "first run", "gray")
    f.arrow([a1["r"], a2["l"]]); f.arrow([a2["r"], a3["l"]])
    f.arrow([a3["r"], a4["l"]], "writes .env · problem.json · STEER.md", c="green", off=(0, -14))
    f.arrow([a4["r"], a5["l"]])
    names = ["Welcome", "You", "Computer", "Paper", "Goal", "Score", "Save"]
    for i, n in enumerate(names):
        f.chip(70 + i * 125, 446, 112, f"{i + 1} · {n}", "green")
    f.text(70, 500, "Checks inputs as you type, keeps secrets off the page, backs up any file it replaces,", 11.5, MUTED, anchor="start", italic=True)
    f.text(70, 516, "and refuses once a run has locked the problem.", 11.5, MUTED, anchor="start", italic=True)
    f.save()


if __name__ == "__main__":
    for theme in ("google", "wiki"):
        use_theme(theme)
        for fn in (fig_control, fig_loop, fig_evidence, fig_tools, fig_journey):
            fn()
