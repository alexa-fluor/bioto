You are implementing one experiment in a research codebase. You have no memory of any
previous work; everything you need is in this prompt and the files it names.
The task (idea, baseline location, data paths, what to change) follows at the end.

## Non-negotiable requirements

1. **One self-contained entry script** under runs/<idea_id>/, plus the exact command to run
   it. It must run correctly from a clean checkout - no hidden state, no manual steps.
2. **Seeds pinned** (python, numpy, torch, cuDNN determinism where cheap). Run the seeds
   you are told to run (default 3: 0 1 2).
3. **The script itself writes runs/<idea_id>/results.json** conforming to
   schemas/results.schema.json. Every number you report comes from that file. Never type
   a number by hand.
4. **`config` in results.json is the FULL resolved config**: every hyperparameter and every
   training-level knob - EMA, label smoothing, width/depth, LR and schedule, warmup, epochs,
   batch size, optimiser, augmentation, precision, early stopping. A knob missing from
   config is a knob nobody can ablate.
5. **Every new component sits behind a config flag** defaulting to baseline behaviour, so
   ablations are config switches, not new code.
6. **Data**: only data/train and data/val (or the subset definition given). There is no test
   set in this workspace. Never try to locate, reconstruct or proxy test labels; if the
   task seems to need them, stop with status "failed" and say so.
7. **Hardware**: RTX 3050, ~5.5 GB usable VRAM. Use fp16/bf16 autocast. If the method cannot
   fit even as a smaller variant, stop with status "infeasible" and the VRAM estimate. Do not
   silently shrink the method until it is a different method.
8. HuggingFace downloads go to ./cache/hf (HF_HOME is set). Precomputed embeddings in
   cache/ are loaded, never recomputed. Paper content only via paper.md, tables/*.csv and
   figures/*.png in cache/<key>/. Never open files under source/ or any .pdf.
9. **No GPU execution.** You never run GPU work and never probe the GPU (no nvidia-smi, no torch.cuda calls, no training, timing or VRAM runs). You write and edit code only. When the code is ready, stop with status "ready_to_launch" and put the exact launch command in "command": `scripts/gpu_launch.sh <phase> [--output-dir DIR]`. The orchestrator launches it; the wrapper writes the PID file and log. Your sandbox is unchanged; danger-full-access is permanently refused - do not ask for it.

## Final message
JSON matching the provided schema. "what_changed" must list EVERY training-level change
you made, including ones you consider minor.
