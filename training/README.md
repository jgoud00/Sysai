# SysAI two-stage training

Run everything below on the separate Linux GPU host, from the extracted bundle
root. Python 3.11 or 3.12, Bash, one GPU and a writable filesystem are assumed.
Keep roughly 45 GB of working disk free for the model cache, two stages,
conversion environment, temporary F16 weights and both quantizations.
Training and conversion are separate processes.

Blocks use `set -eu`, so a failed command closes the shell it runs in. In a
terminal, type `bash` first and paste into that inner shell to keep the window
and the error message.

## Ubuntu and RX 7900 XT, 20 GB

Start from Ubuntu 24.04 with AMD's matching ROCm 6.4 host driver installed,
access to the render devices, Python venv support, Git, CMake and a C++ compiler.
The wheel alone cannot configure the host driver. Check that rocminfo sees gfx1100.
Your user must be in the render and video groups. If not, run
`sudo usermod -aG render,video "$USER"` and reboot.

A Ryzen 7000 CPU also has a small integrated Radeon GPU that ROCm can list. The
check below stops unless the selected device is the 20 GB card. If it stops,
change HIP_VISIBLE_DEVICES to 1 and retry. Export the same value in every new
terminal before training or merging.

```bash
set -eu
export HIP_VISIBLE_DEVICES=0
rocminfo | grep gfx1100
mkdir -p sysai-run
tar -xzf sysai-training.tar.gz -C sysai-run
cd sysai-run
python3 -m venv .train
.train/bin/python -m pip install -U pip
.train/bin/python -m pip install -r training/requirements_rocm.txt
.train/bin/python -m pip check
.train/bin/python -c 'import torch; assert torch.version.hip and torch.cuda.is_available() and torch.cuda.is_bf16_supported(); p=torch.cuda.get_device_properties(0); print(p.name, p.total_memory//2**30, "GiB"); assert p.total_memory > 18*2**30, "Wrong GPU selected"'
.train/bin/python training/sft.py
.train/bin/python training/dpo.py --beta 0.1 --epochs 1
```

PyTorch exposes ROCm devices through torch.cuda. This stack intentionally rejects
--load-in-4bit on ROCm. Native bf16 CUDA GPUs such as A100 can use the same
training commands after installing the CUDA requirements.

## Colab or Kaggle with NVIDIA T4

Select a single GPU runtime. Make sysai-training.tar.gz available in the notebook
working directory. On Kaggle copy it from your attached input into the writable
working directory first. Run each notebook block as a Bash cell with %%bash as
its first line. The separate environment avoids changing the notebook kernel.

```bash
%%bash
set -eu
nvidia-smi
mkdir -p sysai-run
tar -xzf sysai-training.tar.gz -C sysai-run
cd sysai-run
python3 -m venv .train
.train/bin/python -m pip install -U pip
.train/bin/python -m pip install -r training/requirements_cuda.txt
.train/bin/python -m pip check
.train/bin/python -c 'import torch,bitsandbytes; assert torch.version.cuda and torch.cuda.is_available(); print(torch.cuda.get_device_name())'
.train/bin/python training/sft.py --load-in-4bit --save-steps 50
.train/bin/python training/dpo.py --load-in-4bit --save-steps 50
```

A CUDA 12.6 compatible driver is required. The T4 path uses NF4 double quantization
with fp16 compute. Both stacks use microbatch one, eight accumulation steps,
SDPA and non-reentrant gradient checkpointing. No FlashAttention build is required.
Kernel support and available memory vary. The Qwen3.5 linear-attention fallback
can be slow. Reduce --max-seq-len only if every record still fits. Overlength
records stop preprocessing to avoid partial JSON targets.

## Training behavior and resume

This is the second training round. Start from the original base model in a new
folder, never from the first round's checkpoints. SFT measures its loss on
data/val.jsonl at every checkpoint. The commands in that file never appear in
training. It stops after four checks without improvement and keeps the best
checkpoint, so it can end before two epochs.

Both stages verify dataset hashes. Only the training host fetches public base
weights via from_pretrained on first use. For a disconnected machine, pre-stage
the selected Hugging Face model cache and set HF_HUB_OFFLINE=1 before launch.
No remote inference, telemetry service or experiment tracker is used.

Default is Qwen/Qwen3.5-4B. For the text-only alternative append
`--base-model Qwen/Qwen3-4B` to **every** Python entry point, including merge,
export and smoke. `--base-model Qwen/Qwen3.5-2B` is a smaller option that works
the same way. Use a fresh run folder per base. The full multimodal base
retains its frozen visual tower for round-trip compatibility. Exact language
projection paths select standard attention, linear attention and MLP adapters.

The system prompt comes from daemon/prompts.py. The no-thinking chat prefix,
user message and failed-attempt transcript receive no SFT labels. Only the
final compact JSON and EOS are supervised. DPO takes the SFT adapter as the
policy and TRL copies it into a separate frozen reference adapter on the same
base. The final adapter export includes only the aligned policy.

Keep training/checkpoints/ and training/logs/ on persistent storage between
notebook sessions. Two rolling checkpoints are retained per stage. Repeat
the original command with --resume for the latest checkpoint, or specify one.

```bash
.train/bin/python training/sft.py --load-in-4bit --save-steps 50 --resume
.train/bin/python training/dpo.py --load-in-4bit --save-steps 50 --resume training/checkpoints/dpo/checkpoint-50
```

Omit the 4-bit flag on ROCm. Resume only the interrupted stage, preserving the
original rank, base, dataset and precision. Keep the original sft_adapter during
DPO. The final adapters live in training/checkpoints/sft_adapter and dpo_adapter.
Stage metrics include loss history, peak allocated GPU MiB and final Trainer
throughput in samples and steps per second. Interrupted runs may lack final rates.

## Merge, export and test on either host

Run from sysai-run. In a new notebook cell prefix the block with %%bash and
`cd sysai-run`. Keep the pinned llama.cpp commit. Newer converters write a tensor
layout that the laptop's llama.cpp cannot load. Conversion
uses its own environment so converter dependencies cannot replace the training
GPU wheel. The CPU llama.cpp build works on both hosts.

### 16 GB system RAM

Merge runs on the GPU when at least 11 GiB of VRAM is free, which keeps the 4B
weights out of system RAM. Close other GPU programs first. It prints
`Merging on cuda` (also on ROCm) or `Merging on cpu`. Use `--device cuda` to
refuse the CPU fallback. A CPU merge of a 4B base needs roughly 13 GB of free
memory, too tight on a 16 GB machine without swap. Add 16 GB of swap first if
you must merge on CPU, or as a safety margin:

```bash
sudo fallocate -l 16G /swapfile-sysai
sudo chmod 600 /swapfile-sysai
sudo mkswap /swapfile-sysai
sudo swapon /swapfile-sysai
free -h
```

On btrfs create the file with `sudo btrfs filesystem mkswapfile --size 16g
/swapfile-sysai` instead of the first three commands. Swap needs 16 GB of disk
on top of the 45 GB above. Remove it afterwards with
`sudo swapoff /swapfile-sysai && sudo rm /swapfile-sysai`.

### Commands

```bash
set -eu
.train/bin/python training/merge.py
git init -q llama.cpp
git -C llama.cpp fetch --depth 1 https://github.com/ggml-org/llama.cpp.git 372dc5ca157276beb6c67b2e92477e8d662e964a
git -C llama.cpp checkout -q FETCH_HEAD
cmake -S llama.cpp -B llama.cpp/build -DCMAKE_BUILD_TYPE=Release -DGGML_CUDA=OFF -DGGML_HIP=OFF
cmake --build llama.cpp/build --config Release -j 2 --target llama-quantize llama-server
python3 -m venv .convert
.convert/bin/python -m pip install -U pip
.convert/bin/python -m pip install -r llama.cpp/requirements/requirements-convert_hf_to_gguf.txt
.convert/bin/python -m pip install ./llama.cpp/gguf-py 'pydantic>=2.7,<3'
.convert/bin/python training/export_gguf.py --llama-cpp-dir llama.cpp
for kind in Q4_K_M Q8_0; do
  .train/bin/python training/smoke_test_gguf.py --llama-cpp-dir llama.cpp --gguf "models/sysai-$kind.gguf" || echo "SMOKE FAILED: $kind (still send the logs)"
done
cp models/GGUF_MANIFEST.json training/logs/
tar -czf sysai-logs.tar.gz training/logs/*.json
```

Merge reloads the original bf16 base, including after QLoRA, and saves
training/checkpoints/merged_hf. Keep the original directory empty before merging.
Export converts once to temporary F16, quantizes twice, then writes file sizes
and SHA-256 digests to models/GGUF_MANIFEST.json. No vision projector is needed
for text inference.

Export passes --no-mtp for Qwen3.5 because Transformers drops the unused
multi-token prediction head.

Smoke launches a temporary loopback-only llama-server and sends the GBNF with
each request. Default input is 50 nonbenchmark lines in training/smoke_prompts.txt.
Override with --prompts local.txt --limit 10. A single invalid response marks
that file as failed, but the logs are still packed. Median wall latency excludes model startup. Token rates come from
llama.cpp generation timings. No generated command is executed.

## Return exactly three files

1. models/sysai-Q4_K_M.gguf
2. models/sysai-Q8_0.gguf
3. sysai-logs.tar.gz containing training/logs/*.json including the manifest copy

Place both GGUFs in models/ on the laptop. Extract the log archive from the repo
root and verify the files before inference.

```bash
tar -xzf sysai-logs.tar.gz
python - <<'PY'
from pathlib import Path
import hashlib, json
for name, info in json.loads(Path("training/logs/GGUF_MANIFEST.json").read_text())["files"].items():
    file = Path("models") / name
    with file.open("rb") as stream:
        if file.stat().st_size != info["size_bytes"] or hashlib.file_digest(stream, "sha256").hexdigest() != info["sha256"]:
            raise SystemExit(f"Mismatch: {name}")
    print("Verified", name)
PY
```

The frozen benchmark stays on the laptop. The transfer script uses an explicit
file list and checks the data inside the new archive before replacing the old one.
