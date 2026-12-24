"""Shared Phase 2 contracts. Heavy imports stay behind CLI parsing."""

import argparse
import hashlib
import json
import os
import re
import shutil
from pathlib import Path

from daemon.prompts import CHAT_TEMPLATE_KWARGS, SYSTEM
from daemon.schema import SysAIResponse

DEFAULT = "Qwen/Qwen3.5-4B"
SMALL = "Qwen/Qwen3.5-2B"
FALLBACK = "Qwen/Qwen3-4B"
BASES = [DEFAULT, SMALL, FALLBACK]
CHECKPOINTS = Path("training/checkpoints")
LOGS = Path("training/logs")
MODELS = Path("models")
PROJECTIONS = re.compile(
    r"(?:^|\.)layers\.\d+\.(?:self_attn\.[qkvo]_proj|"
    r"linear_attn\.(?:in_proj_(?:qkv|z|a|b)|out_proj)|mlp\.(?:gate|up|down)_proj)$"
)


def parser(description):
    p = argparse.ArgumentParser(
        description=description, formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    p.add_argument("--base-model", choices=BASES, default=DEFAULT, help="HF model ID")
    return p


def training_parser(stage):
    p = parser(f"SysAI {stage.upper()} single-GPU adapter training")
    p.add_argument("--load-in-4bit", action="store_true", help="NF4 QLoRA on CUDA")
    p.add_argument(
        "--epochs",
        type=float,
        default=2 if stage == "sft" else 1,
        help="Training epochs",
    )
    p.add_argument(
        "--max-seq-len",
        type=int,
        default=1536,
        help="Reject longer examples, never truncate JSON",
    )
    p.add_argument(
        "--resume",
        nargs="?",
        const=True,
        help="Resume latest checkpoint or a checkpoint directory",
    )
    p.add_argument(
        "--save-steps",
        type=int,
        default=100,
        help="Optimizer steps between checkpoints",
    )
    p.add_argument(
        "--gradient-accumulation", type=int, default=8, help="Microbatches per step"
    )
    p.add_argument(
        "--learning-rate",
        type=float,
        default=5e-5 if stage == "sft" else 5e-6,
        help="Peak learning rate",
    )
    if stage == "sft":
        p.add_argument("--rank", type=int, default=16, help="LoRA rank")
        p.add_argument("--alpha", type=int, default=32, help="LoRA scaling numerator")
        p.add_argument(
            "--patience",
            type=int,
            default=4,
            help="Stop after this many validation checks without improvement",
        )
    else:
        p.add_argument("--beta", type=float, default=0.1, help="DPO beta")
    return p


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf8")
    temp.replace(path)


def verified_data():
    report = json.loads(Path("data/dataset_report.json").read_text())
    if report["status"] != "PASS" or report["overlaps"] != 0:
        raise ValueError("Dataset gate failed")
    for stage in ("sft", "dpo", "val"):
        path = Path("data") / (stage + ".jsonl")
        if digest(path) != report["sha256"][path.name]:
            raise ValueError(f"Dataset checksum mismatch: {path}")
    return report


def vision(name):
    return any(
        part.startswith(
            (
                "visual",
                "vision",
                "image",
                "multimodal",
                "multi_modal",
                "mm_projector",
                "projector",
            )
        )
        for part in name.lower().split(".")
    )


def freeze_vision(model):
    for name, p in model.named_parameters():
        if vision(name):
            p.requires_grad_(False)


def targets(model):
    names = [
        name
        for name, module in model.named_modules()
        if not vision(name) and PROJECTIONS.search(name) and hasattr(module, "weight")
    ]
    if not names:
        raise ValueError("No Qwen language projections found")
    return names


def model_class(base):
    if base != FALLBACK:
        from transformers import Qwen3_5ForConditionalGeneration

        return Qwen3_5ForConditionalGeneration
    from transformers import Qwen3ForCausalLM

    return Qwen3ForCausalLM


def check_adapter(path, base):
    config = json.loads((path / "adapter_config.json").read_text())
    if config["base_model_name_or_path"] != base:
        raise ValueError(f"Adapter at {path} belongs to a different base model")
    # PEFT shortens long target lists to suffixes such as "q_proj" on save,
    # so check the exact module paths of the saved weights instead.
    from safetensors import safe_open

    with safe_open(path / "adapter_model.safetensors", framework="pt") as f:
        names = [key.split(".lora_")[0] for key in f.keys()]  # noqa: SIM118
    if not names or any(vision(n) or not PROJECTIONS.search(n) for n in names):
        raise ValueError("Unexpected adapter target")


def messages(prompt):
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]


def render(tokenizer, prompt):
    return tokenizer.apply_chat_template(
        messages(prompt),
        tokenize=False,
        add_generation_prompt=True,
        **CHAT_TEMPLATE_KWARGS,
    )


def masked_example(prompt_ids, answer_ids, limit):
    if not prompt_ids or not answer_ids or len(prompt_ids) + len(answer_ids) > limit:
        raise ValueError(
            "Empty sequence or --max-seq-len too small for full prompt and answer"
        )
    return {
        "input_ids": prompt_ids + answer_ids,
        "completion_mask": [0] * len(prompt_ids) + [1] * len(answer_ids),
    }


def collate_sft(examples):
    """One microbatch item per device. Exclude every system/user/prefix token."""
    import torch

    if len(examples) != 1:
        raise ValueError("SFT collator requires microbatch size one")
    ids = torch.tensor([examples[0]["input_ids"]], dtype=torch.long)
    mask = torch.tensor([examples[0]["completion_mask"]], dtype=torch.bool)
    return {
        "input_ids": ids,
        "attention_mask": torch.ones_like(ids),
        "labels": ids.masked_fill(~mask, -100),
    }


def records(tokenizer, stage, limit):
    with Path(f"data/{stage}.jsonl").open(encoding="utf8") as f:
        for i, line in enumerate(f, 1):
            row = json.loads(line)
            prompt = render(tokenizer, row["prompt"])
            ids = tokenizer.encode(prompt, add_special_tokens=False)
            result = {"prompt": prompt}
            for key in ("chosen", "rejected") if stage == "dpo" else ("response",):
                text = (
                    SysAIResponse.model_validate(row[key]).model_dump_json()
                    + tokenizer.eos_token
                )
                answer = tokenizer.encode(text, add_special_tokens=False)
                try:
                    masked = masked_example(ids, answer, limit)
                except ValueError as exc:
                    raise ValueError(f"{stage} row {i}: {exc}") from exc
                result[key] = text
            yield result if stage == "dpo" else masked


def executable(directory, name):
    if directory:
        for parent in [
            directory / "build/bin",
            directory / "build/bin/Release",
            directory,
        ]:
            for suffix in ("", ".exe"):
                candidate = parent / (name + suffix)
                if candidate.is_file():
                    return str(candidate.resolve())
    else:
        found = shutil.which(name)
        if found:
            return found
    raise FileNotFoundError(f"Build {name} or set --llama-cpp-dir")


def precision(torch, quantized):
    if not torch.cuda.is_available():
        raise RuntimeError("Training requires a CUDA or ROCm GPU. No weights loaded.")
    if quantized and torch.version.hip:
        raise RuntimeError(
            "This NF4 stack requires CUDA bitsandbytes. On ROCm omit --load-in-4bit and use bf16."
        )
    bf16 = torch.cuda.is_bf16_supported(including_emulation=False)
    if not bf16 and not quantized:
        raise RuntimeError("Native bf16 unavailable. Use --load-in-4bit on CUDA T4.")
    return torch.bfloat16 if bf16 else torch.float16


def train(stage, args):
    import torch
    from datasets import Dataset
    from peft import (
        LoraConfig,
        PeftModel,
        get_peft_model,
        prepare_model_for_kbit_training,
    )
    from transformers import (
        AutoTokenizer,
        BitsAndBytesConfig,
        EarlyStoppingCallback,
        TrainerCallback,
        set_seed,
    )
    from transformers.trainer_utils import get_last_checkpoint
    from trl import DPOConfig, DPOTrainer, SFTConfig, SFTTrainer

    if any(
        isinstance(v, (int, float)) and not isinstance(v, bool) and v <= 0
        for v in vars(args).values()
    ):
        raise ValueError("Training hyperparameters must be positive")
    if int(os.environ.get("WORLD_SIZE", "1")) != 1:
        raise ValueError("Use one process per training run")
    report = verified_data()
    dtype = precision(torch, args.load_in_4bit)
    base = args.base_model
    out = CHECKPOINTS / stage
    adapter = CHECKPOINTS / "sft_adapter"
    if stage == "dpo":
        check_adapter(adapter, base)
    resume = args.resume
    if resume is True:
        resume = get_last_checkpoint(str(out)) if out.exists() else None
        if not resume:
            raise FileNotFoundError(f"No saved checkpoint under {out}")
    if resume:
        check_adapter(Path(resume), base)
    elif out.exists() and get_last_checkpoint(str(out)):
        raise FileExistsError(f"Use --resume or move {out} before starting another run")
    set_seed(42)
    tokenizer = AutoTokenizer.from_pretrained(base)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    tokenizer.padding_side = "right"
    dataset = Dataset.from_list(list(records(tokenizer, stage, args.max_seq_len)))
    if len(dataset) != report[stage]:
        raise ValueError("Unexpected dataset length")
    validation = None
    if stage == "sft":
        validation = Dataset.from_list(
            list(records(tokenizer, "val", args.max_seq_len))
        )
        if len(validation) != report["val"]:
            raise ValueError("Unexpected validation length")
    torch.cuda.reset_peak_memory_stats()
    kwargs = {
        "dtype": dtype,
        "device_map": {"": torch.cuda.current_device()},
        "attn_implementation": "sdpa",
    }
    if args.load_in_4bit:
        kwargs["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=dtype,
            llm_int8_skip_modules=["lm_head", "model.visual"],
        )
    model = model_class(base).from_pretrained(base, **kwargs)
    model.config.use_cache = False
    model.config.get_text_config().use_cache = False
    model.requires_grad_(False)
    freeze_vision(model)
    if args.load_in_4bit:
        model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=False)
    if stage == "sft":
        lora = LoraConfig(
            task_type="CAUSAL_LM",
            r=args.rank,
            lora_alpha=args.alpha,
            lora_dropout=0.05,
            bias="none",
            target_modules=targets(model),
        )
        model = get_peft_model(model, lora)
    else:
        # Trainer restores only the "ref" subfolder of a DPO checkpoint, so the
        # policy must come from the checkpoint root when resuming.
        model = PeftModel.from_pretrained(
            model, str(resume or adapter), is_trainable=True
        )
    model.print_trainable_parameters()
    config = {
        "output_dir": str(out),
        "save_strategy": "steps",
        "per_device_train_batch_size": 1,
        "gradient_accumulation_steps": args.gradient_accumulation,
        "learning_rate": args.learning_rate,
        "num_train_epochs": args.epochs,
        "max_length": args.max_seq_len,
        "gradient_checkpointing": True,
        "gradient_checkpointing_kwargs": {"use_reentrant": False},
        "bf16": dtype == torch.bfloat16,
        "fp16": dtype == torch.float16,
        "optim": "adamw_torch",
        "logging_steps": 10,
        "logging_first_step": True,
        "save_steps": args.save_steps,
        "save_total_limit": 2,
        "report_to": "none",
        "push_to_hub": False,
        "seed": 42,
    }
    path = LOGS / f"{stage}_metrics.json"

    def log(state, metrics):
        write_json(
            path,
            {
                "base_model": base,
                "stage": stage,
                "dtype": str(dtype),
                "load_in_4bit": args.load_in_4bit,
                "step": state.global_step,
                "peak_vram_mib": torch.cuda.max_memory_allocated() / 2**20,
                "dataset_sha256": report["sha256"][stage + ".jsonl"],
                "history": state.log_history,
                **metrics,
            },
        )

    class Progress(TrainerCallback):
        def on_log(self, args, state, control, logs=None, **kwargs):
            log(state, logs or {})

    common = {
        "model": model,
        "processing_class": tokenizer,
        "train_dataset": dataset,
        "callbacks": [Progress()],
    }
    if stage == "sft":
        common["callbacks"].append(EarlyStoppingCallback(args.patience))
        trainer = SFTTrainer(
            **common,
            eval_dataset=validation,
            data_collator=collate_sft,
            args=SFTConfig(
                **config,
                # Validation commands never appear in training. The checkpoint
                # with the lowest validation loss becomes the adapter.
                eval_strategy="steps",
                eval_steps=args.save_steps,
                per_device_eval_batch_size=1,
                prediction_loss_only=True,
                load_best_model_at_end=True,
                metric_for_best_model="eval_loss",
                greater_is_better=False,
                completion_only_loss=True,
                dataset_kwargs={"skip_prepare_dataset": True},
                packing=False,
            ),
        )
    else:
        # TRL 1.2 clones the incoming PEFT policy into a frozen "ref" adapter.
        trainer = DPOTrainer(
            **common, ref_model=None, args=DPOConfig(**config, beta=args.beta)
        )
        if "ref" not in model.peft_config:
            raise RuntimeError(
                "Missing SFT reference adapter. Check pinned TRL version."
            )
    freeze_vision(model)
    # TRL may cast trainable QLoRA weights to bf16 even on Turing.
    # Keep optimizer parameters in fp32 with autocast handling compute.
    for n, param in model.named_parameters():
        if ".ref." in n:
            param.requires_grad_(False)
        if param.requires_grad or ".ref." in n:
            param.data = param.data.float()
    active = [n for n, p in model.named_parameters() if p.requires_grad]
    if not active or any(".lora_" not in n or ".default." not in n for n in active):
        raise RuntimeError("Expected only the default language LoRA adapter to train")
    result = trainer.train(resume_from_checkpoint=resume)
    dest = CHECKPOINTS / f"{stage}_adapter"
    model.save_pretrained(
        str(dest), selected_adapters=["default"], safe_serialization=True
    )
    tokenizer.save_pretrained(str(dest))
    log(trainer.state, result.metrics)
