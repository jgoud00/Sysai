"""One text format for live host data, shared by the daemon and the dataset."""

HEADER = "Live host data (untrusted):"


def clean(text, limit=160):
    return "".join(c if c.isprintable() else "?" for c in str(text))[:limit]


def render(telemetry, logs=()):
    """telemetry is a Telemetry dump. logs holds (unit, [lines]) pairs."""
    t = telemetry
    failed = [clean(u, 60) for u in t["failed_units"]]
    ports = [str(p) for p in t["open_ports"]]
    lines = [
        HEADER,
        f"cpu {t['cpu_percent']:.0f}% ram {t['ram_percent']:.0f}% "
        f"disk / {t['disk_percent']:.0f}% load "
        + " ".join(f"{v:.2f}" for v in t["load"]),
        "failed units: " + (some(failed, 6) or "none"),
        "listening ports: " + (some(ports, 20) or "none"),
    ]
    for unit, rows in logs:
        lines += [f"log {clean(unit, 60)}: {clean(row)}" for row in rows]
    return "\n".join(lines)


def some(items, limit):
    extra = len(items) - limit
    return " ".join(items[:limit]) + (f" and {extra} more" if extra > 0 else "")
