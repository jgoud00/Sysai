from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Text = Annotated[str, Field(min_length=1, pattern=r"\S")]
Percent = Annotated[float, Field(ge=0, le=100)]
Count = Annotated[int, Field(ge=0)]
Positive = Annotated[float, Field(ge=0)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Risk(StrEnum):
    READ_ONLY = "READ_ONLY"
    MUTATING = "MUTATING"
    DESTRUCTIVE = "DESTRUCTIVE"


class SysAIResponse(Contract):
    diagnosis: Text
    command: Text
    flags_explained: dict[Text, Text]
    risk_level: Risk
    rollback_command: Text
    needs_followup_check: Text

    @model_validator(mode="after")
    def rollback(self) -> Self:
        if self.risk_level == Risk.READ_ONLY:
            if self.rollback_command != "NONE":
                raise ValueError("read-only requires NONE")
        elif self.rollback_command.strip().upper() == "NONE":
            raise ValueError("provide an undo command")
        return self


class Telemetry(Contract):
    cpu_percent: Percent
    ram_percent: Percent
    disk_percent: Percent
    load: tuple[Positive, Positive, Positive]
    failed_units: list[Text]
    open_ports: list[Annotated[int, Field(ge=1, le=65535)]]


class Query(Contract):
    prompt: Annotated[Text, Field(max_length=8192)]
    telemetry: Telemetry | None = None
    stderr: Text | None = None


class Proposal(Contract):
    id: Text
    response: SysAIResponse
    effective_risk: Risk
    reason: str | None = None
    # Facts read by sysaid itself. The model does not write them.
    findings: list[Text] = Field(default_factory=list, max_length=12)


class Incident(Contract):
    id: Text
    timestamp: AwareDatetime
    unit: Text
    alert: Text


class RollbackRecord(Contract):
    id: Text
    timestamp: AwareDatetime
    etc_snapshot: Text
    unit_snapshot: Text
    restored: bool


class Metrics(Contract):
    tokens_per_second: Positive
    p50_ms: Positive
    p95_ms: Positive
    ram_mib: Count
    blocked_destructive: Count


class Decision(Contract):
    id: Text
    status: Literal["approved", "rejected", "rolled_back"]
    output: str | None = None


class Health(Contract):
    status: Literal["ok"]
    mock: bool
    watchd: Literal["up", "down", "unknown"] = "unknown"
