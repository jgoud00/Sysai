import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import json
import subprocess
from tempfile import TemporaryDirectory

from training.common import (
    CHECKPOINTS,
    FALLBACK,
    MODELS,
    digest,
    executable,
    parser,
    write_json,
)


def verify(path):
    with path.open("rb") as f:
        if f.read(4) != b"GGUF" or path.stat().st_size <= 4:
            raise ValueError(f"Invalid GGUF file: {path}")


def main():
    p = parser("Convert merged HF weights and produce both offline GGUF files")
    p.add_argument("--llama-cpp-dir", type=Path, default=Path("llama.cpp"))
    args = p.parse_args()
    merged = CHECKPOINTS / "merged_hf"
    if json.loads((merged / "sysai.json").read_text())["base_model"] != args.base_model:
        p.error("--base-model differs from merged checkpoint")
    quantize = executable(args.llama_cpp_dir, "llama-quantize")
    converter = args.llama_cpp_dir / "convert_hf_to_gguf.py"
    MODELS.mkdir(exist_ok=True)
    manifest = {"base_model": args.base_model, "files": {}}
    with TemporaryDirectory(dir=MODELS) as scratch:
        full = Path(scratch) / "sysai-f16.gguf"
        subprocess.run(
            [
                sys.executable,
                str(converter),
                str(merged),
                "--outfile",
                str(full),
                "--outtype",
                "f16",
                # Transformers drops the Qwen3.5 MTP head but keeps its config
                # count. Without this flag the GGUF declares a missing layer.
                *([] if args.base_model == FALLBACK else ["--no-mtp"]),
            ],
            check=True,
        )
        verify(full)
        for kind in ("Q4_K_M", "Q8_0"):
            path = Path(scratch) / f"sysai-{kind}.gguf"
            subprocess.run([quantize, str(full), str(path), kind], check=True)
            verify(path)
            manifest["files"][path.name] = {
                "size_bytes": path.stat().st_size,
                "sha256": digest(path),
            }
        for name in manifest["files"]:
            (Path(scratch) / name).replace(MODELS / name)
    write_json(MODELS / "GGUF_MANIFEST.json", manifest)
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
