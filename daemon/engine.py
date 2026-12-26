"""Proposal lifecycle: ask the model, let the guard decide, act once on approval."""

import re
import time
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Lock
from uuid import uuid4

from daemon.inference import ModelError
from daemon.schema import (
    Decision,
    Health,
    Metrics,
    Proposal,
    Query,
    Risk,
    SysAIResponse,
)
from guard import effective_risk
from guard.changes import Plan, Planner, Probe
from guard.execute import execute
from guard.policy import Block

EXPIRY = 900
PENDING = 200
READ_TIMEOUT = 60
CHANGE_TIMEOUT = 600


# "Create a folder called demo" names no place, so the model has to guess one.
CREATE = re.compile(
    r"\b(create|make|add|new)\b.*\b(folder|directory|dir|file)\b", re.IGNORECASE
)
PLACE = re.compile(
    r"[/~\n]|\b(in|inside|into|under|within|at|on|from|here|home)\b", re.IGNORECASE
)


def located(prompt, home):
    """Add the user's own folder to a request that creates something somewhere."""
    if not CREATE.search(prompt) or PLACE.search(prompt):
        return prompt
    if not re.fullmatch(r"/home/[\w.-]+", home):
        return prompt
    return f"{prompt.strip().rstrip('.!?')} in {home}"


class Refused(Exception):
    def __init__(self, code, reason):
        super().__init__(reason)
        self.code = code


@dataclass
class Action:
    uid: int
    created: float
    risk: Risk
    plan: Plan | None
    command: str
    status: str = "pending"


def rss_mib(pid):
    try:
        text = Path(f"/proc/{pid}/status").read_text()
        return int(re.search(r"VmRSS:\s+(\d+)", text)[1]) // 1024
    except (OSError, TypeError):
        return 0


class Engine:
    def __init__(self, model, store, host, work, incidents, probe=None):
        self.model = model
        self.store = store
        self.host = host
        self.work = work
        self.incident_feed = incidents
        self.probe = probe or Probe()
        self.actions = {}
        self.blocked = 0
        self.lock = Lock()
        self.changing = Lock()

    def plan(self, id, command, caller, model_risk):
        planner = Planner(
            caller, self.probe, str(self.store.folder(id)), str(self.store.etc)
        )
        plan = planner.plan(command)
        if plan.risk == Risk.READ_ONLY and model_risk == Risk.MUTATING:
            # The higher rating wins, so it still needs approval and a snapshot.
            plan = replace(plan, risk=Risk.MUTATING, undo="true")
        return plan

    def query(self, body, caller):
        query = Query.model_validate(body)
        evidence = self.host.describe(query.prompt)
        findings = self.host.findings(query.prompt, self.incident_feed.read())
        try:
            question = located(query.prompt, caller.home)
            answer = self.model.ask(question, query.stderr, evidence)
        except ModelError as e:
            if not findings:
                raise
            facts = "\n  ".join(findings)
            raise ModelError(f"{e}\nWhat the system shows:\n  {facts}") from e
        id = uuid4().hex
        plan = reason = None
        if answer.risk_level == Risk.DESTRUCTIVE:
            risk, reason = Risk.DESTRUCTIVE, "The model rated this request destructive"
        else:
            try:
                plan = self.plan(id, answer.command, caller, answer.risk_level)
                risk = effective_risk(answer.risk_level, plan.risk)
            except Block as e:
                risk, reason = Risk.DESTRUCTIVE, str(e)
        if plan:
            # Show exactly the bytes that will run and the verified undo.
            answer = SysAIResponse.model_validate(
                answer.model_dump()
                | {
                    "command": plan.script,
                    "risk_level": risk,
                    "rollback_command": plan.undo,
                }
            )
        proposal = Proposal(
            id=id,
            response=answer,
            effective_risk=risk,
            reason=reason,
            findings=findings,
        )
        now = time.monotonic()
        with self.lock:
            self.blocked += risk == Risk.DESTRUCTIVE
            for old in [k for k, a in self.actions.items() if now - a.created > EXPIRY]:
                del self.actions[old]
            while len(self.actions) >= PENDING:
                del self.actions[next(iter(self.actions))]
            self.actions[id] = Action(caller.uid, now, risk, plan, answer.command)
        return proposal

    def claim(self, id, caller, status):
        """Move a pending action once. Other users' actions look unknown."""
        with self.lock:
            action = self.actions.get(id)
            if not action or caller.uid not in (0, action.uid):
                raise Refused(404, "Unknown action")
            if time.monotonic() - action.created > EXPIRY:
                raise Refused(409, "Proposal expired. Ask again")
            if action.status != "pending":
                raise Refused(409, "Already decided")
            if status == "approved" and action.risk == Risk.DESTRUCTIVE:
                raise Refused(403, "Blocked by policy")
            action.status = status
            return action

    def approve(self, id, caller):
        action = self.claim(id, caller, "approved")
        plan = action.plan
        try:
            if plan.risk == Risk.READ_ONLY:
                _, output = execute(
                    plan.script, caller, plan.as_root, self.work, READ_TIMEOUT
                )
                return Decision(
                    id=id, status="approved", output=output or "[no output]"
                )
            with self.changing:
                model_risk = Risk.MUTATING if plan.undo == "true" else Risk.READ_ONLY
                if self.plan(id, action.command, caller, model_risk) != plan:
                    raise Refused(
                        409, "The system changed since this proposal. Ask again"
                    )
                data = self.store.snapshot(id, plan, caller)
                try:
                    code, output = execute(
                        plan.script, caller, plan.as_root, self.work, CHANGE_TIMEOUT
                    )
                    data["failed"] = bool(code)
                finally:
                    self.store.finish(data)
            return Decision(id=id, status="approved", output=output or "Change applied")
        except Block as e:
            raise Refused(409, str(e)) from e

    def reject(self, id, caller):
        self.claim(id, caller, "rejected")
        return Decision(id=id, status="rejected")

    def rollback(self, id, caller):
        with self.changing:
            try:
                data = self.store.load(id)
            except KeyError as e:
                raise Refused(404, "Unknown action") from e
            if caller.uid not in (0, data["uid"]):
                raise Refused(404, "Unknown action")
            if data["restored"]:
                raise Refused(409, "Already rolled back")
            plan = data["plan"]
            try:
                Planner(caller, self.probe).undo_ready(plan, data["after"])
                changed = self.store.conflicts(data)
                if changed:
                    names = ", ".join(changed[:3])
                    raise Block(f"/etc changed after this action: {names}")
                code, output = execute(
                    plan["undo"], caller, plan["as_root"], self.work, CHANGE_TIMEOUT
                )
                if code and not data.get("failed"):
                    raise Block("Undo failed: " + output)
                self.store.restore_etc(data)
            except Block as e:
                raise Refused(409, str(e)) from e
            data["restored"] = True
            self.store.save(id, data)
        return Decision(id=id, status="rolled_back", output=output or "Change undone")

    def snapshots(self, caller):
        rows = [r for r in self.store.all() if caller.uid in (0, r["uid"])]
        return [self.store.public(r) for r in rows[:20]]

    def telemetry(self, _):
        return self.host.telemetry()

    def incidents(self, _):
        return self.incident_feed.read()

    def health(self, _):
        return Health(status="ok", mock=False, watchd=self.incident_feed.status())

    def metrics(self, _):
        rate, p50, p95 = self.model.stats()
        pid = "".join(
            self.host.lines(
                "systemctl", "show", "-p", "MainPID", "--value", "sysai-llama"
            )
        ).strip()
        return Metrics(
            tokens_per_second=rate,
            p50_ms=p50,
            p95_ms=p95,
            ram_mib=rss_mib(pid) + rss_mib("self"),
            blocked_destructive=self.blocked,
        )
