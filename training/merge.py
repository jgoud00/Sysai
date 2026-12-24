import shutil
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from training.common import CHECKPOINTS, check_adapter, model_class, parser, write_json

# A 4B bf16 base is about 9.3 GB (8.7 GiB). Leave headroom for merge copies.
GPU_FREE_BYTES = 11 * 2**30


def pick_device(torch, choice):
    if choice != "auto":
        return choice
    if torch.cuda.is_available() and torch.cuda.mem_get_info()[0] >= GPU_FREE_BYTES:
        return "cuda"
    return "cpu"


def main():
    p = parser("Merge the aligned adapter into an unquantized bf16 base")
    p.add_argument(
        "--device",
        choices=["auto", "cuda", "cpu"],
        default="auto",
        help="auto uses a CUDA or ROCm GPU with 11 GiB free, else CPU",
    )
    args = p.parse_args()
    import torch
    from peft import PeftModel
    from transformers.utils import cached_file

    adapter = CHECKPOINTS / "dpo_adapter"
    dest = CHECKPOINTS / "merged_hf"
    check_adapter(adapter, args.base_model)
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError(f"Move the previous {dest} before merging")
    device = pick_device(torch, args.device)
    print(f"Merging on {device}", flush=True)
    base = model_class(args.base_model).from_pretrained(
        args.base_model, dtype=torch.bfloat16, device_map={"": device}
    )
    merged = PeftModel.from_pretrained(base, str(adapter)).merge_and_unload(
        safe_merge=True
    )
    merged.eval()
    merged.config.get_text_config().use_cache = True
    merged.save_pretrained(dest, safe_serialization=True, max_shard_size="1GB")
    # Training never changes the tokenizer. Copy the original files because the
    # llama.cpp converter's Transformers 4 cannot read a version 5 re-export.
    for name in ("tokenizer.json", "tokenizer_config.json", "chat_template.jinja"):
        source = cached_file(
            args.base_model, name, _raise_exceptions_for_missing_entries=False
        )
        if source:
            shutil.copyfile(source, dest / name)
        elif name != "chat_template.jinja":
            raise FileNotFoundError(f"{args.base_model} has no {name}")
    write_json(
        dest / "sysai.json", {"base_model": args.base_model, "dtype": "bfloat16"}
    )


if __name__ == "__main__":
    main()
