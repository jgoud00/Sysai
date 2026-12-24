"""Grammar-constrained calls to a local llama-server. Loopback or Unix socket only."""

import http.client
import json
import socket
import time
from collections import deque
from importlib.resources import files
from statistics import quantiles
from threading import Lock
from urllib.parse import urlsplit

from daemon.prompts import SYSTEM
from daemon.schema import SysAIResponse

DEFAULT = "unix:/run/sysai-llama/llama.sock"


class ModelError(RuntimeError):
    pass


class UnixConnection(http.client.HTTPConnection):
    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def literal(text):
    """Stop user text and logs from forging chat turns."""
    return (
        text.replace("<|", "< |")
        .replace("<think>", "< think>")
        .replace("</think>", "< /think>")
    )


def prompt_text(prompt, stderr=None, evidence=""):
    text = prompt.strip()
    if stderr:
        text += "\nstderr: " + stderr.strip()[-2000:]
    if evidence:
        text += "\n" + evidence
    return (
        f"<|im_start|>system\n{SYSTEM}<|im_end|>\n"
        f"<|im_start|>user\n{literal(text)}<|im_end|>\n"
        "<|im_start|>assistant\n<think>\n\n</think>\n\n"
    )


class Model:
    def __init__(self, url=DEFAULT, timeout=180):
        self.url = url
        self.timeout = timeout
        if not url.startswith("unix:"):
            parts = urlsplit(url)
            if parts.scheme != "http" or parts.hostname not in {"127.0.0.1", "::1"}:
                raise ValueError("The model server must be local")
        self.grammar = files("daemon").joinpath("response.gbnf").read_text("utf8")
        self.lock = Lock()
        self.latency = deque(maxlen=200)
        self.rates = deque(maxlen=20)

    def call(self, payload):
        if self.url.startswith("unix:"):
            conn = UnixConnection(self.url[5:], self.timeout)
        else:
            parts = urlsplit(self.url)
            conn = http.client.HTTPConnection(
                parts.hostname, parts.port, timeout=self.timeout
            )
        try:
            conn.request(
                "POST",
                "/completion",
                json.dumps(payload),
                {"Content-Type": "application/json"},
            )
            response = conn.getresponse()
            body = response.read(1 << 20)
            if response.status != 200:
                raise ModelError(f"Model server returned HTTP {response.status}")
            return json.loads(body)
        except (OSError, http.client.HTTPException, ValueError) as e:
            raise ModelError("Model server is unavailable or still loading") from e
        finally:
            conn.close()

    def ask(self, prompt, stderr=None, evidence=""):
        payload = {
            "prompt": prompt_text(prompt, stderr, evidence),
            "grammar": self.grammar,
            "n_predict": 768,
            "temperature": 0,
            "seed": 42,
            "stream": False,
            "cache_prompt": True,
        }
        with self.lock:
            start = time.perf_counter()
            result = self.call(payload)
            self.latency.append(1000 * (time.perf_counter() - start))
        rate = (result.get("timings") or {}).get("predicted_per_second")
        if rate:
            self.rates.append(float(rate))
        try:
            return SysAIResponse.model_validate_json(result["content"])
        except (KeyError, ValueError) as e:
            raise ModelError(
                "The model gave an incomplete answer. Try rewording"
            ) from e

    def stats(self):
        times = list(self.latency)
        if not times:
            return 0, 0, 0
        cuts = (
            quantiles(times, n=20, method="inclusive") if len(times) > 1 else times * 19
        )
        rate = sum(self.rates) / len(self.rates) if self.rates else 0
        return round(rate, 1), round(cuts[9]), round(cuts[18])
