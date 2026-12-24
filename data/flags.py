"""Explain every option in a command, or fail so a missing entry is noticed."""

import re

from data.annotate import FLAGS
from guard.policy import parse

EXTRA = {
    "systemctl": {
        "-p": "show only these properties",
        "--state": "filter by state",
        "--type": "unit type",
        "-l": "do not shorten lines",
    },
    "journalctl": {
        "-o": "output format",
        "-t": "syslog identifier",
        "--output-fields": "fields to include",
        "--grep": "filter message text",
        "--list-boots": "list recorded boots",
    },
    "ps": {
        "-C": "select by command name",
        "--forest": "draw parent and child processes as a tree",
        "--no-headers": "omit the header",
    },
    "lsof": {
        "-c": "processes whose name starts with this",
        "-n": "do not resolve addresses",
        "-P": "show port numbers",
        "+L1": "only files with no remaining link",
        "-p": "select process ID",
        "-i": "network files",
    },
    "ss": {
        "-H": "omit the header",
        "-n": "numeric addresses",
        "-t": "TCP",
        "-l": "listening sockets",
        "-p": "show processes",
        "-s": "summary",
    },
    "ip": {"-br": "brief output", "-s": "statistics"},
    "iptables": {
        "-L": "list rules of a chain",
        "-S": "print rules as commands",
        "-n": "numeric output",
        "-v": "show counters",
        "--line-numbers": "number the rules",
    },
    "du": {
        "-x": "stay on one filesystem",
        "-h": "human-readable sizes",
        "--max-depth": "folder levels to show",
    },
    "findmnt": {"-T": "find the mount that contains this path", "-o": "columns"},
    "lsblk": {"-o": "columns"},
    "getfacl": {"-p": "keep the leading slash"},
    "namei": {"-l": "long format with owner and mode"},
    "stat": {"-c": "output format"},
    "find": {"-xdev": "stay on one filesystem", "-ls": "show details", "-o": "or"},
    "apt-get": {
        "-s": "simulate only",
        "--only-upgrade": "upgrade installed packages only",
        "-y": "do not ask again",
    },
    "apt": {"--upgradable": "packages with a newer version"},
    "vmstat": {},
    "crontab": {"-l": "list entries", "-u": "whose crontab"},
    "cut": {"-d": "field separator", "-f": "fields to keep"},
    "grep": {"-s": "hide errors about missing files", "-h": "omit file names"},
    "awk": {"-F": "field separator"},
    "usermod": {"-a": "append instead of replacing", "-G": "supplementary groups"},
    "wc": {"-l": "count lines"},
}
VALUED = {
    "ps": "oCup",
    "journalctl": "uponSt",
    "systemctl": "p",
    "lsof": "cp",
    "findmnt": "To",
    "lsblk": "o",
    "stat": "c",
    "head": "n",
    "tail": "n",
    "cut": "df",
    "awk": "F",
    "crontab": "u",
    "grep": "ABCme",
    "sort": "kt",
}


def lookup(tool, flag):
    return EXTRA.get(tool, {}).get(flag) or FLAGS.get(tool, {}).get(flag)


def describe(tool, arg):
    name = arg.split("=", 1)[0]
    found = lookup(tool, name)
    if found:
        return found
    if arg.startswith("--") or tool == "find":
        raise KeyError(f"{tool} {arg}")
    parts = []
    for c in arg[1:]:
        text = lookup(tool, "-" + c)
        if not text:
            raise KeyError(f"{tool} -{c}")
        parts.append(text)
        if c in VALUED.get(tool, ""):
            break
    return ", ".join(parts)


def explain(command):
    found = {}
    for words, *_ in parse(command)[0]:
        tool, *args = words
        skip = False
        for i, arg in enumerate(args):
            if skip:
                skip = False
                continue
            if (
                tool == "find"
                and i
                and args[i - 1] in {"-mmin", "-mtime", "-perm", "-size"}
            ):
                continue
            if tool == "find" and arg == "-exec":
                found.setdefault(arg, []).append((tool, describe(tool, arg)))
                break
            if arg == "+L1" or re.match(r"-[a-zA-Z0-9-]", arg):
                if tool == "iptables" and arg == "-P":
                    continue
                text = describe(tool, arg)
                shown = arg.split("=", 1)[0] if arg.startswith("--") else arg
                if (tool, text) not in found.setdefault(shown, []):
                    found[shown].append((tool, text))
                valued = VALUED.get(tool, "")
                skip = (
                    not arg.startswith("--") and arg[-1] in valued and i + 1 < len(args)
                )
    return {
        flag: uses[0][1] if len(uses) == 1 else "; ".join(f"{t}: {x}" for t, x in uses)
        for flag, uses in found.items()
    }
