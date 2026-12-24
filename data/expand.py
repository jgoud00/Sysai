"""Turn skills into concrete commands and prompts."""

import hashlib
import re
from itertools import product

from data.skills import CHANGE, READ


def combinations(values):
    """Keys such as "svc,port" move together."""
    keys = list(values)
    for picked in product(*(values[k] for k in keys)):
        result = {}
        for key, value in zip(keys, picked, strict=True):
            if "," in key:
                result.update(zip(key.split(","), value, strict=True))
            else:
                result[key] = value
        yield result


def key(command):
    return hashlib.sha256(command.encode()).hexdigest()[:16]


def instances():
    """Yield one entry per distinct command."""
    for kind, skills in (("read", READ), ("change", CHANGE)):
        for number, s in enumerate(skills):
            for values in combinations(s.values):
                safe = {k: re.escape(str(v)) for k, v in values.items()}
                command = s.command.format(**values)
                yield {
                    "key": key(command),
                    "kind": kind,
                    "skill": f"{kind}-{number}",
                    "domain": s.domain,
                    "command": command,
                    "undo": s.undo.format(**values),
                    "diagnosis": s.diagnosis.format(**values),
                    "check": s.check.format(**values),
                    "asks": [a.format(**values) for a in s.asks],
                    "expect": s.expect.format(**safe) if kind == "read" else "",
                    "empty": s.empty,
                    # Logs may quote error text of the services they describe.
                    "lenient": "journalctl" in command,
                }
