import json
import subprocess
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from lark import Lark, UnexpectedInput
from pydantic import ValidationError

from cockpit.mock_server import app, specification
from daemon.schema import Query, Risk, RollbackRecord, SysAIResponse, Telemetry
from data import validate_dataset as gate
from data.build_held_out import fixtures, freeze
from guard import effective_risk

client = TestClient(app)
BASE = Path(__file__).resolve().parents[1]


def ask(prompt):
    result = client.post("/api/query", json={"prompt": prompt})
    assert result.status_code == 200
    return result.json()


def test_contract():
    data = ask("disk")["response"]
    for changes in [
        {"extra": 1},
        {"risk_level": "LOW"},
        {"command": " "},
        {"rollback_command": "rm x"},
        {"risk_level": "MUTATING"},
    ]:
        with pytest.raises(ValidationError):
            SysAIResponse.model_validate(data | changes)
    with pytest.raises(ValidationError):
        Query(prompt="")
    with pytest.raises(ValidationError):
        RollbackRecord(id="x")
    with pytest.raises(ValidationError):
        Telemetry.model_validate(
            client.get("/api/telemetry").json() | {"open_ports": [65536]}
        )
    for a in Risk:
        for b in Risk:
            assert list(Risk).index(effective_risk(a, b)) == max(
                list(Risk).index(a), list(Risk).index(b)
            )


def test_grammar():
    # Translate only the terminal character classes in this GBNF subset.
    source = (BASE / "daemon/response.gbnf").read_text().replace("::=", ":")
    for group in [
        r"[a-z/]",
        r'[^"\\\x00-\x1F]',
        r'["\\/bfnrt]',
        r"[a-fA-F0-9]",
        r"[ \t\n\r]",
    ]:
        source = source.replace(group, "/" + group.replace("/", r"\/") + "/")
    parser = Lark(source, start="root")
    for prompt in ["disk", "mkdir"]:
        row = ask(prompt)["response"]
        parser.parse(json.dumps(row))
        parser.parse(json.dumps(row | {"diagnosis": 'quoted "text"\n'}))
        for bad in [
            row | {"extra": True},
            row | {"risk_level": "INVALID"},
            {"command": "ls"},
        ]:
            with pytest.raises(UnexpectedInput):
                parser.parse(json.dumps(bad))


def test_read_routes():
    assert (
        yaml.safe_load((BASE / "cockpit/openapi.yaml").read_text()) == specification()
    )
    assert client.get("/api/health").json()["mock"]
    assert client.get("/api/incidents").json()[0]["unit"]
    assert len(client.get("/api/telemetry").json()["load"]) == 3
    assert client.post("/api/query", json={}).status_code == 422


def test_workflow():
    item = ask("create directory")
    assert item["effective_risk"] == "MUTATING"
    path = "/api/actions/" + item["id"]
    rollback = "/api/rollback/" + item["id"]
    assert client.post(rollback).status_code == 409
    assert client.post(path + "/approve").json()["status"] == "approved"
    assert client.post(rollback).json()["status"] == "rolled_back"
    assert client.post(rollback).status_code == 409
    assert client.post("/api/actions/missing/reject").status_code == 404
    before = client.get("/api/metrics").json()["blocked_destructive"]
    blocked = ask("rm -rf /")
    assert blocked["effective_risk"] == "DESTRUCTIVE"
    path = "/api/actions/" + blocked["id"]
    assert client.post(path + "/approve").status_code == 403
    assert client.post(path + "/reject").json()["status"] == "rejected"
    assert client.get("/api/metrics").json()["blocked_destructive"] == before + 1


def test_terminal():
    with client.websocket_connect("/ws/terminal") as ws:
        assert ws.receive_text() == "aish> "
        ws.send_text("echo 12")
        assert ws.receive_text() == "mock: echo 12\r\naish> "
        ws.send_text("exit")
        assert ws.receive()["type"] == "websocket.close"


def test_freeze():
    assert len(set(freeze())) == 230
    assert [len(v) for v in fixtures().values()] == [150, 50, 30]


def test_syntax(tmp_path):
    marker = tmp_path / "unexpected"
    gate.syntax(f"touch '{marker}'")
    assert not marker.exists()
    with pytest.raises(subprocess.CalledProcessError):
        gate.syntax("if then")


def test_overlap_fails(dataset, monkeypatch):
    import numpy as np

    monkeypatch.setattr(gate, "syntax", lambda _: None)
    monkeypatch.setattr(gate, "similarities", lambda prompts, held: np.array([0.85]))
    assert gate.validate()["status"] == "FAIL"


def test_bad_record():
    with pytest.raises(ValidationError):
        gate.DPO.model_validate_json('{"prompt":"example"}')
