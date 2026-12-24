import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import json
import secrets
import socket
import subprocess
import time
from contextlib import contextmanager
from statistics import median
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener

from daemon.prompts import SYSTEM
from daemon.schema import SysAIResponse
from training.common import LOGS, digest, executable, parser, write_json


def prompt_text(text):
    # Both supported Qwen templates use this empty thinking prefix when disabled.
    return (
        f"<|im_start|>system\n{SYSTEM}<|im_end|>\n"
        f"<|im_start|>user\n{text.strip()}<|im_end|>\n"
        "<|im_start|>assistant\n<think>\n\n</think>\n\n"
    )


@contextmanager
def server(args):
    binary = executable(args.llama_cpp_dir, "llama-server")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    token = secrets.token_hex(16)
    opener = build_opener(ProxyHandler({}))

    def call(endpoint, payload=None):
        req = Request(
            f"http://127.0.0.1:{port}/{endpoint}",
            data=None if payload is None else json.dumps(payload).encode(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
            },
        )
        with opener.open(req, timeout=300 if payload else 2) as r:
            return json.load(r)

    proc = subprocess.Popen(
        [
            binary,
            "-m",
            str(args.gguf),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--api-key",
            token,
            "-c",
            "4096",
            "-np",
            "1",
            "-ngl",
            str(args.gpu_layers),
        ]
    )
    try:
        deadline = time.monotonic() + 180
        while proc.poll() is None:
            try:
                if call("health").get("status") == "ok":
                    break
            except (URLError, TimeoutError, ConnectionError):
                pass
            if time.monotonic() > deadline:
                raise TimeoutError("llama-server did not become ready")
            time.sleep(0.5)
        else:
            raise RuntimeError(f"llama-server exited with {proc.returncode}")
        yield call
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def evaluate(call, prompts, grammar):
    latency = []
    rates = []
    errors = []
    for i, text in enumerate(prompts, 1):
        start = time.perf_counter()
        result = call(
            "completion",
            {
                "prompt": prompt_text(text),
                "grammar": grammar,
                "n_predict": 768,
                "temperature": 0,
                "seed": 42,
                "stream": False,
                "cache_prompt": False,
            },
        )
        latency.append(1000 * (time.perf_counter() - start))
        rates.append(float(result["timings"]["predicted_per_second"]))
        try:
            SysAIResponse.model_validate_json(result["content"])
        except ValueError as e:
            errors.append({"line": i, "error": str(e)})
    return {
        "status": "FAIL" if errors else "PASS",
        "count": len(prompts),
        "valid": len(prompts) - len(errors),
        "valid_percent": 100 * (len(prompts) - len(errors)) / len(prompts),
        "errors": errors,
        "median_latency_ms": median(latency),
        "median_tokens_per_second": median(rates),
    }


def main():
    p = parser(
        "Run local grammar-constrained llama.cpp checks, never execute suggestions"
    )
    p.add_argument("--gguf", type=Path, required=True)
    p.add_argument(
        "--llama-cpp-dir", type=Path, help="Default searches PATH for llama-server"
    )
    p.add_argument("--prompts", type=Path, default=Path("training/smoke_prompts.txt"))
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--gpu-layers", type=int, default=0, help="CPU by default")
    args = p.parse_args()
    prompts = [
        s.strip()
        for s in args.prompts.read_text(encoding="utf8").splitlines()
        if s.strip()
    ]
    if args.limit < 1 or len(prompts) < args.limit or not args.gguf.is_file():
        p.error("Supply a GGUF file and at least --limit nonblank prompt lines")
    manifest = args.gguf.with_name("GGUF_MANIFEST.json")
    if manifest.exists():
        info = json.loads(manifest.read_text(encoding="utf8"))
        entry = info["files"].get(args.gguf.name)
        if entry and (
            info["base_model"] != args.base_model
            or entry["size_bytes"] != args.gguf.stat().st_size
            or entry["sha256"] != digest(args.gguf)
        ):
            p.error("GGUF or --base-model does not match the export manifest")
    grammar = Path("daemon/response.gbnf").read_text(encoding="utf8")
    with server(args) as call:
        result = evaluate(call, prompts[: args.limit], grammar)
    result.update(base_model=args.base_model, gguf=args.gguf.name)
    write_json(LOGS / f"{args.gguf.stem}_smoke.json", result)
    print(json.dumps(result, indent=2))
    if result["errors"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
