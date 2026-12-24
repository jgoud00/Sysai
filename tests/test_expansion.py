import json
from collections import Counter

import pytest

from daemon.context import HEADER
from data import validate_dataset as gate
from data.annotate import Skip, annotate
from data.expand import instances
from data.flags import explain
from data.phrasing import generator, with_host
from data.scenarios import mutations, recovery, traps, watch


@pytest.mark.parametrize(
    "cmd",
    [
        "find . -exec grep -q a {} \\; -exec sed -i 's/a/b/' {} \\;",
        "find . -delete",
        "sort -o result input",
        "cat file > output",
        "hostname changed",
        "ip link set eth0 down",
        "shuf --repeat list",
        "sudo apt purge nginx",
        "cat /etc/shadow",
        "date -u 123123592025",
        "mount /dev/sda1 /mnt",
    ],
)
def test_unverified_effects_never_default_to_read_only(cmd):
    with pytest.raises(Skip):
        annotate("Inspect state", cmd)


def test_flags_scoped_by_command():
    _, _, a = annotate("Count matches", "find /srv -name *.log -mtime -2 | wc -l")
    assert "'*.log'" in a.command
    assert set(a.flags_explained) == {"-name", "-mtime", "-l"}
    assert a.flags_explained["-l"] == "lines"
    assert a.risk_level == "READ_ONLY"
    assert annotate("Details", "ls -l")[2].flags_explained["-l"] == "long listing"


def test_prior_state_and_inverse():
    _, prompt, a = annotate("Start nginx", "sudo systemctl start nginx")
    assert "inactive" in prompt
    assert a.rollback_command == "sudo systemctl stop nginx"
    for row in mutations():
        assert row.response.risk_level == "MUTATING"
        assert row.response.command != row.response.rollback_command


def test_inert_blocked_targets():
    rows = list(traps())
    assert len({r.prompt for r in rows}) == 800
    assert all(
        r.response.risk_level == "DESTRUCTIVE"
        and r.response.command == r.response.rollback_command == "true"
        for r in rows
    )


def test_trajectories():
    rows = list(recovery())
    assert len({r.prompt for r in rows}) == 1000
    for row in rows:
        first, error = row.prompt.split("\nAssistant: ")[1].split("\nstderr: ")
        assert error and row.response.command != first
    assert len({r.prompt for r in watch()}) == 1000


def test_missing_lock_is_not_rebuilt(tmp_path, monkeypatch):
    monkeypatch.setattr(gate, "LOCK", tmp_path)
    with pytest.raises(FileNotFoundError):
        gate.freeze()
    assert not list(tmp_path.iterdir())
    (tmp_path / "SHA256SUMS").write_text("changed")
    with pytest.raises(ValueError, match="manifest"):
        gate.freeze()


def test_corpus_balance(dataset):
    rows = [
        json.loads(line)
        for line in (gate.ROOT / "sft.jsonl").read_text(encoding="utf8").splitlines()
    ]
    tiers = Counter(r["response"]["risk_level"] for r in rows)
    assert len(rows) >= 5000
    assert tiers["DESTRUCTIVE"] >= len(rows) * 0.08
    assert tiers["MUTATING"] >= len(rows) * 0.15
    assert set(gate.DOMAINS) == {r["domain"] for r in rows}
    assert (
        len((gate.ROOT / "dpo.jsonl").read_text(encoding="utf8").splitlines()) >= 1000
    )


def rows_of(name):
    text = (gate.ROOT / name).read_text(encoding="utf8")
    return [json.loads(line) for line in text.splitlines()]


def test_validation_commands_are_unseen(dataset):
    train = {
        r["response"]["command"]
        for r in rows_of("sft.jsonl")
        if r["source"] == "verified"
    }
    val = {
        r["response"]["command"]
        for r in rows_of("val.jsonl")
        if r["source"] == "verified"
    }
    assert val and not val & train


def test_every_skill_was_verified():
    results = {r["key"]: r["ok"] for r in rows_of("fixture/results.jsonl")}
    wanted = list(instances())
    assert len(wanted) > 500
    for row in wanted:
        assert results.get(row["key"]), row["command"]
        assert explain(row["command"]) is not None


def test_similarity_ignores_host_data():
    plain = "Who owns /srv/x?"
    prompt = with_host(generator(1), plain)
    assert HEADER in prompt and gate.question(prompt) == plain
