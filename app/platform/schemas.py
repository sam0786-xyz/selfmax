"""Shared schemas used by every module and the dashboard.

All models reject unknown fields and timezone-naive timestamps: records and
model output are validated strictly before they are stored or acted on.
"""

from enum import StrEnum
from typing import Any, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Domain(StrEnum):
    FINANCE = "finance"
    BODY = "body"
    SKIN = "skin"
    GROWTH = "growth"
    PLATFORM = "platform"


class Provenance(StrEnum):
    USER_ENTERED = "user_entered"
    DEVICE_SOURCED = "device_sourced"
    MODEL_ESTIMATED = "model_estimated"
    EXTERNAL = "external"


class Record(StrictModel):
    """Base for every stored domain record (meals, workouts, observations, ...)."""

    id: str = Field(min_length=1)
    domain: Domain
    owner: str = Field(min_length=1)
    schema_version: int = Field(ge=1)
    provenance: Provenance
    model: str | None = None  # model name and version, required for model-estimated values
    created_at: AwareDatetime

    @model_validator(mode="after")
    def model_matches_provenance(self) -> Self:
        if (self.provenance == Provenance.MODEL_ESTIMATED) != (self.model is not None):
            raise ValueError("model is required for model_estimated records and not allowed otherwise")
        return self


# --- Agent manifest and health ---


class Manifest(StrictModel):
    domain: Domain
    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    capabilities: list[str]  # e.g. "growth.weekly_summary"


class HealthStatus(StrEnum):
    OK = "ok"
    DEGRADED = "degraded"
    DOWN = "down"


class Health(StrictModel):
    domain: Domain
    status: HealthStatus
    checked_at: AwareDatetime
    detail: str | None = None


# --- Errors ---


class ErrorResponse(StrictModel):
    code: str = Field(min_length=1)
    message: str
    request_id: str = Field(min_length=1)


# --- Recommendations and decisions ---


class Priority(StrEnum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"


class RecommendationStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    DISMISSED = "dismissed"
    SNOOZED = "snoozed"
    EXECUTED = "executed"
    FAILED = "failed"


class ActionType(StrEnum):
    """What a recommendation proposes. The user's response is a Decision."""

    REVIEW = "review"
    ACCEPT = "accept"
    SCHEDULE = "schedule"
    TRACK = "track"
    WATCHLIST = "watchlist"


class ProposedAction(StrictModel):
    type: ActionType
    payload: dict[str, Any] = Field(default_factory=dict)


class Evidence(StrictModel):
    source: str = Field(min_length=1)  # a record reference such as "body/workouts/123", or a URL
    description: str = Field(min_length=1)
    observed_at: AwareDatetime | None = None


class Recommendation(StrictModel):
    id: str = Field(min_length=1)
    agent: Domain
    owner: str = Field(min_length=1)
    schema_version: int = Field(ge=1)
    title: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    rationale: str = Field(min_length=1)
    evidence: list[Evidence] = Field(min_length=1)  # recommendations must be grounded in records or sources
    created_at: AwareDatetime
    expires_at: AwareDatetime | None = None
    priority: Priority = Priority.NORMAL
    status: RecommendationStatus = RecommendationStatus.PENDING
    proposed_action: ProposedAction
    requires_approval: bool = True

    @model_validator(mode="after")
    def expires_after_creation(self) -> Self:
        if self.expires_at is not None and self.expires_at <= self.created_at:
            raise ValueError("expires_at must be after created_at")
        return self


class Decision(StrEnum):
    APPROVE = "approve"
    EDIT = "edit"
    DISMISS = "dismiss"
    SNOOZE = "snooze"


class DecisionRequest(StrictModel):
    decision: Decision
    snooze_until: AwareDatetime | None = None  # required for snooze only
    edited_payload: dict[str, Any] | None = None  # required for edit only

    @model_validator(mode="after")
    def fields_match_decision(self) -> Self:
        if (self.decision == Decision.SNOOZE) != (self.snooze_until is not None):
            raise ValueError("snooze_until is required for snooze and not allowed otherwise")
        if (self.decision == Decision.EDIT) != (self.edited_payload is not None):
            raise ValueError("edited_payload is required for edit and not allowed otherwise")
        return self
