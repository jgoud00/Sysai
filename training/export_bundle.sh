#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python - <<'PY'
import hashlib
import json
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

report=json.loads(Path("data/dataset_report.json").read_text())
if report["status"]!="PASS" or report["overlaps"]!=0:
    raise SystemExit("Dataset validation required")
files=["data/sft.jsonl","data/dpo.jsonl","data/val.jsonl","data/dataset_report.json","data/NOTICE.md",
       "daemon/__init__.py","daemon/prompts.py","daemon/schema.py","daemon/response.gbnf",
       "pyproject.toml"]
files += ["training/"+name for name in (
    "__init__.py","common.py","sft.py","dpo.py","merge.py","export_gguf.py",
    "smoke_test_gguf.py","smoke_prompts.txt","requirements_common.txt",
    "requirements_cuda.txt","requirements_rocm.txt","export_bundle.sh","README.md")]
root=Path.cwd()
with TemporaryDirectory(dir=".") as temp:
    archive=Path(temp)/"sysai-training.tar.gz"
    with tarfile.open(archive,"w:gz") as tar:
        for name in files:
            path=root/name
            if not path.is_file() or path.resolve()!=path:
                raise SystemExit(f"Missing or linked file: {name}")
            tar.add(path,arcname=name,recursive=False)
    with tarfile.open(archive,"r:gz") as tar:
        for stage in ("sft","dpo","val"):
            name=stage+".jsonl"
            blob=tar.extractfile("data/"+name).read()
            if hashlib.sha256(blob).hexdigest()!=report["sha256"][name] or len(blob.splitlines())!=report[stage]:
                raise SystemExit(f"Dataset checksum or row count mismatch: {name}")
    archive.replace(archive.name)
    print("Verified sysai-training.tar.gz", Path(archive.name).stat().st_size, "bytes")
PY
