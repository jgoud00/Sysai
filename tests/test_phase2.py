import hashlib
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import torch
from torch import nn

from daemon.prompts import SYSTEM
from training import common as c
from training import export_gguf, merge, smoke_test_gguf

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "name", ["sft", "dpo", "merge", "export_gguf", "smoke_test_gguf"]
)
def test_cli(name):
    cmd = [sys.executable, f"training/{name}.py"]
    result = subprocess.run(
        [*cmd, "--base-model", c.FALLBACK, "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "--base-model" in result.stdout
    assert (
        subprocess.run(
            [*cmd, "--base-model", "bad"], cwd=ROOT, capture_output=True, check=False
        ).returncode
        == 2
    )


def test_defaults():
    args = c.training_parser("sft").parse_args([])
    assert (args.base_model, args.rank, args.alpha, args.epochs, args.max_seq_len) == (
        c.DEFAULT,
        16,
        32,
        2,
        1536,
    )
    dpo = c.training_parser("dpo").parse_args(
        ["--base-model", c.FALLBACK, "--resume", "--load-in-4bit"]
    )
    assert dpo.beta == 0.1 and dpo.epochs == 1 and dpo.resume and dpo.load_in_4bit


def test_freeze_and_target():
    model = nn.Module()
    for name in ("visual", "language_model", "multi_modal_projector", "vision_tower"):
        tower = nn.Module()
        layer = nn.Module()
        layer.self_attn = nn.ModuleDict({"q_proj": nn.Linear(2, 2)})
        layer.linear_attn = nn.ModuleDict({"in_proj_qkv": nn.Linear(2, 2)})
        layer.mlp = nn.ModuleDict({"up_proj": nn.Linear(2, 2)})
        tower.layers = nn.ModuleList([layer])
        setattr(model, name, tower)
    model.lm_head = nn.Linear(2, 2)
    c.freeze_vision(model)
    assert all(
        p.requires_grad == name.startswith(("language_model", "lm_head"))
        for name, p in model.named_parameters()
    )
    assert len(c.targets(model)) == 3
    assert all(name.startswith("language_model.") for name in c.targets(model))


def test_mask():
    batch = c.collate_sft([c.masked_example([11, 21, 31], [32, 33, 2], 6)])
    assert batch["labels"].tolist() == [[-100, -100, -100, 32, 33, 2]]
    assert batch["attention_mask"].sum().item() == 6
    assert batch["input_ids"][0, 0].item() == 11
    with pytest.raises(ValueError):
        c.masked_example([1], [2, 3], 2)


def test_disabled_thinking():
    def template(messages, **kwargs):
        assert messages[0]["content"] == SYSTEM and messages[1]["content"] == "disk"
        assert kwargs["enable_thinking"] is False and kwargs["add_generation_prompt"]
        return "prefix"

    assert c.render(SimpleNamespace(apply_chat_template=template), "disk") == "prefix"


def test_precision():
    cuda = SimpleNamespace(
        is_available=lambda: True, is_bf16_supported=lambda **kwargs: False
    )
    device = SimpleNamespace(
        cuda=cuda,
        version=SimpleNamespace(hip=None),
        float16=torch.float16,
        bfloat16=torch.bfloat16,
    )
    assert c.precision(device, True) == torch.float16
    device.version.hip = "6.4"
    cuda.is_bf16_supported = lambda **kwargs: True
    assert c.precision(device, False) == torch.bfloat16
    with pytest.raises(RuntimeError, match="ROCm"):
        c.precision(device, True)


def test_merge_device():
    cuda = SimpleNamespace(
        is_available=lambda: True, mem_get_info=lambda: (19 * 2**30, 20 * 2**30)
    )
    gpu = SimpleNamespace(cuda=cuda)
    assert merge.pick_device(gpu, "auto") == "cuda"
    assert merge.pick_device(gpu, "cpu") == "cpu"
    cuda.mem_get_info = lambda: (4 * 2**30, 20 * 2**30)
    assert merge.pick_device(gpu, "auto") == "cpu"
    cuda.is_available = lambda: False
    assert merge.pick_device(gpu, "auto") == "cpu"


def test_export_mock(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    c.write_json(c.CHECKPOINTS / "merged_hf/sysai.json", {"base_model": c.DEFAULT})
    monkeypatch.setattr(sys, "argv", ["export_gguf.py", "--llama-cpp-dir", "tools"])
    monkeypatch.setattr(export_gguf, "executable", lambda *_: "quantizer")

    def fake(cmd, check):
        assert check
        if cmd[0] == "quantizer":
            Path(cmd[2]).write_bytes(b"GGUF" + cmd[3].encode())
        else:
            assert "--no-mtp" in cmd
            Path(cmd[cmd.index("--outfile") + 1]).write_bytes(b"GGUFfake")

    monkeypatch.setattr(subprocess, "run", fake)
    export_gguf.main()
    files = json.loads((c.MODELS / "GGUF_MANIFEST.json").read_text())["files"]
    assert set(files) == {"sysai-Q4_K_M.gguf", "sysai-Q8_0.gguf"}
    for name, meta in files.items():
        assert c.digest(c.MODELS / name) == meta["sha256"]
        assert (c.MODELS / name).stat().st_size == meta["size_bytes"]


def test_smoke_mock():
    prompts = (ROOT / "training/smoke_prompts.txt").read_text().splitlines()
    assert len(set(prompts)) == 50
    grammar = (ROOT / "daemon/response.gbnf").read_text()
    with (ROOT / "data/v1/sft.jsonl").open(encoding="utf8") as f:
        answer = json.loads(next(f))["response"]

    def call(endpoint, payload):
        assert endpoint == "completion" and payload["grammar"] == grammar
        assert SYSTEM in payload["prompt"]
        return {"timings": {"predicted_per_second": 12}, "content": json.dumps(answer)}

    assert smoke_test_gguf.evaluate(call, prompts, grammar)["valid"] == 50
    answer.pop("command")
    assert smoke_test_gguf.evaluate(call, ["bad"], grammar)["status"] == "FAIL"


def test_bundle(dataset):
    git = Path(os.getenv("ProgramFiles", "C:/Program Files")) / "Git/bin/bash.exe"
    bash = os.getenv("SYSAI_BASH") or (
        str(git) if os.name == "nt" and git.exists() else "bash"
    )
    subprocess.run([bash, "training/export_bundle.sh"], cwd=ROOT, check=True)
    with tarfile.open(ROOT / "sysai-training.tar.gz") as tar:
        names = set(tar.getnames())
        assert all(
            m.isfile()
            and not Path(m.name).is_absolute()
            and ".." not in Path(m.name).parts
            for m in tar
        )
        assert not any(
            "held_out" in name or "checkpoints/" in name or "logs/" in name
            for name in names
        )
        assert {
            "daemon/prompts.py",
            "daemon/schema.py",
            "daemon/response.gbnf",
            "pyproject.toml",
            "training/requirements_cuda.txt",
            "training/requirements_rocm.txt",
        } <= names
        report = json.load(tar.extractfile("data/dataset_report.json"))
        assert report["status"] == "PASS"
        for stage in ("sft", "dpo", "val"):
            blob = tar.extractfile(f"data/{stage}.jsonl").read()
            assert len(blob.splitlines()) == report[stage]
            assert (
                hashlib.sha256(blob).hexdigest() == report["sha256"][stage + ".jsonl"]
            )
        for name in ("sft", "dpo", "common", "merge", "export_gguf", "smoke_test_gguf"):
            path = f"training/{name}.py"
            source = tar.extractfile(path).read()
            assert (
                source == (ROOT / path).read_bytes()
                and b"Phase 2 " + name.encode() + b" is disabled" not in source
            )
            compile(source, path, "exec")


def test_smoke_rejects_mismatched_artifact(tmp_path, monkeypatch):
    path = tmp_path / "sample.gguf"
    path.write_bytes(b"GGUFbad")
    c.write_json(
        tmp_path / "GGUF_MANIFEST.json",
        {
            "base_model": c.DEFAULT,
            "files": {path.name: {"size_bytes": 7, "sha256": "wrong"}},
        },
    )
    monkeypatch.setattr(sys, "argv", ["smoke_test_gguf.py", "--gguf", str(path)])
    with pytest.raises(SystemExit) as err:
        smoke_test_gguf.main()
    assert err.value.code == 2


def save_adapter(path, base, module):
    from safetensors.torch import save_file

    # PEFT writes shortened suffixes here, never the full module paths.
    c.write_json(
        path / "adapter_config.json",
        {"base_model_name_or_path": base, "target_modules": [module.split(".")[-1]]},
    )
    save_file(
        {f"base_model.model.{module}.lora_A.weight": torch.zeros(1, 1)},
        path / "adapter_model.safetensors",
    )


@pytest.mark.parametrize("base", [c.DEFAULT, c.SMALL])
def test_reject_wrong_adapter(tmp_path, base):
    save_adapter(tmp_path, base, "model.language_model.layers.0.mlp.down_proj")
    c.check_adapter(tmp_path, base)
    with pytest.raises(ValueError, match="different base"):
        c.check_adapter(tmp_path, c.FALLBACK)
    save_adapter(tmp_path, base, "model.visual.layers.0.mlp.down_proj")
    with pytest.raises(ValueError, match="target"):
        c.check_adapter(tmp_path, base)
