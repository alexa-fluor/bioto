"""Kaggle launcher smoke test: report the GPU, write a trivial results.json, exit."""
import json, os, sys
import torch

out = {"cuda": torch.cuda.is_available(),
       "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
       "torch": torch.__version__, "argv": sys.argv[1:],
       "cwd": os.getcwd(), "resume_dir": os.environ.get("KAGGLE_RESUME_DIR")}
print(json.dumps(out))
os.makedirs("/kaggle/working", exist_ok=True)
json.dump(out, open("/kaggle/working/results.json", "w"))
