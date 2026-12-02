"""Recommendations: storage, decisions, permission checks, and the audit trail.

Domain modules propose recommendations from their own records each time the
daily overview is built. A recommendation's ID is derived from a key naming
the condition behind it (for example, a run of low-protein days), so a
dismissed or snoozed recommendation stays decided for as long as that same
condition lasts, and comes back only for a new one.
"""

import hashlib
import json
import logging
import uuid
from collections.abc import Callable
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import AwareDatetime, Field

from app.platform import config, firestore
from app.platform.auth import require_access
from app.platform.schemas import (
    ActionType,
    Decision,
    DecisionRequest,
    Domain,
    Evidence,
    Priority,
    ProposedAction,
    Recommendation,
    RecommendationStatus,
    StrictModel,
)

logger = logging.getLogger("selfmax")

RECOMMENDATIONS = "platform_recommendations"
AUDIT = "platform_audit"
RECOMMENDATION_ID = r"^[0-9a-f]{32}$"
MAX_EDITED_PAYLOAD_BYTES = 2000

# What each agent may propose. Approval runs an action only if it is listed here
# and has an executor below, whatever a recommendation's stored content says.
ALLOWED_ACTIONS: dict[Domain, set[ActionType]] = {
    Domain.BODY: {ActionType.REVIEW},
    Domain.FINANCE: {ActionType.REVIEW},
    Domain.GROWTH: {ActionType.REVIEW},
    Domain.SKIN: {ActionType.REVIEW},
}

# A `review` asks the user to look at something; approving it acknowledges it.
EXECUTORS: dict[ActionType, Callable[[Recommendation], str]] = {
    ActionType.REVIEW: lambda recommendation: "acknowledged",
}


def recommendation_id(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:32]


def review(
    agent: Domain,
    key: str,
    title: str,
    summary: str,
    rationale: str,
    evidence: list[Evidence],
    now: datetime,
    priority: Priority = Priority.NORMAL,
) -> Recommendation:
    """A recommendation asking the user to review something."""
    return Recommendation(
        id=recommendation_id(key),
        agent=agent,
        owner=config.OWNER,
        schema_version=1,
        title=title,
        summary=summary,
        rationale=rationale,
        evidence=evidence,
        created_at=now,
        priority=priority,
        proposed_action=ProposedAction(type=ActionType.REVIEW),
    )


class StoredRecommendation(StrictModel):
    recommendation: Recommendation
    snooze_until: AwareDatetime | None = None
    decided_at: AwareDatetime | None = None


class AuditEntry(StrictModel):
    id: str
    at: AwareDatetime
    recommendation_id: str
    agent: Domain
    decision: Decision
    action_type: ActionType
    outcome: str = Field(min_length=1)  # acknowledged, dismissed, snoozed, edited, refused
    request_id: str


# --- Storage ---


class RecommendationStore:
    def _ref(self):
        return firestore.client().collection(RECOMMENDATIONS)

    def get_many(self, ids: list[str]) -> dict[str, StoredRecommendation]:
        snapshots = firestore.client().get_all([self._ref().document(i) for i in ids])
        return {s.id: StoredRecommendation.model_validate(s.to_dict()) for s in snapshots if s.exists}

    def put(self, stored: StoredRecommendation) -> None:
        self._ref().document(stored.recommendation.id).set(stored.model_dump(mode="json"))


class AuditLog:
    def record(self, entry: AuditEntry) -> None:
        firestore.client().collection(AUDIT).document(entry.id).set(entry.model_dump(mode="json"))


def get_recommendation_store() -> RecommendationStore:
    return RecommendationStore()


def get_audit_log() -> AuditLog:
    return AuditLog()


# --- Logic ---


_PRIORITY_ORDER = {Priority.HIGH: 0, Priority.NORMAL: 1, Priority.LOW: 2}


def _visible(stored: StoredRecommendation, now: datetime) -> bool:
    status = stored.recommendation.status
    return status == RecommendationStatus.PENDING or (
        status == RecommendationStatus.SNOOZED and stored.snooze_until is not None and stored.snooze_until <= now
    )


def sync(store, proposed: list[Recommendation], now: datetime) -> list[Recommendation]:
    """Store newly proposed recommendations, refresh the wording of known ones
    (keeping their status, creation time and any edit), and return those still
    awaiting a decision, most important first."""
    existing = store.get_many([r.id for r in proposed]) if proposed else {}
    visible = []
    for fresh in proposed:
        stored = existing.get(fresh.id)
        if stored is None:
            merged = StoredRecommendation(recommendation=fresh)
        else:
            kept = stored.recommendation
            merged = stored.model_copy(
                update={
                    "recommendation": fresh.model_copy(
                        update={"created_at": kept.created_at, "status": kept.status, "proposed_action": kept.proposed_action}
                    )
                }
            )
        if merged != stored:
            store.put(merged)
        if _visible(merged, now):
            visible.append(merged.recommendation)
    return sorted(visible, key=lambda r: (_PRIORITY_ORDER[r.priority], r.created_at))


def decide(store, audit, recommendation_id: str, request: DecisionRequest, now: datetime, request_id: str) -> Recommendation:
    stored = store.get_many([recommendation_id]).get(recommendation_id)
    if stored is None:
        raise HTTPException(status_code=404, detail="Recommendation not found.")
    recommendation = stored.recommendation
    if recommendation.status not in (RecommendationStatus.PENDING, RecommendationStatus.SNOOZED):
        raise HTTPException(status_code=409, detail="This recommendation has already been decided.")

    def record(outcome: str) -> None:
        audit.record(
            AuditEntry(
                id=uuid.uuid4().hex,
                at=now,
                recommendation_id=recommendation.id,
                agent=recommendation.agent,
                decision=request.decision,
                action_type=recommendation.proposed_action.type,
                outcome=outcome,
                request_id=request_id,
            )
        )

    def audit_and_store(outcome: str, status: RecommendationStatus, **changes) -> Recommendation:
        record(outcome)
        updated = recommendation.model_copy(update={"status": status, **changes})
        store.put(stored.model_copy(update={"recommendation": updated, "decided_at": now, "snooze_until": request.snooze_until}))
        return updated

    match request.decision:
        case Decision.DISMISS:
            return audit_and_store("dismissed", RecommendationStatus.DISMISSED)
        case Decision.SNOOZE:
            if request.snooze_until <= now:
                raise HTTPException(status_code=422, detail="Snooze until a time in the future.")
            return audit_and_store("snoozed", RecommendationStatus.SNOOZED)
        case Decision.EDIT:
            if len(json.dumps(request.edited_payload)) > MAX_EDITED_PAYLOAD_BYTES:
                raise HTTPException(status_code=422, detail="The edited proposal is too large.")
            action = recommendation.proposed_action.model_copy(update={"payload": request.edited_payload})
            return audit_and_store("edited", RecommendationStatus.PENDING, proposed_action=action)
        case Decision.APPROVE:
            action_type = recommendation.proposed_action.type
            permitted = (
                recommendation.owner == config.OWNER
                and action_type in ALLOWED_ACTIONS.get(recommendation.agent, set())
                and action_type in EXECUTORS
            )
            if not permitted:
                record("refused")
                logger.warning("Refused %s action for %s request_id=%s", action_type, recommendation.agent, request_id)
                raise HTTPException(status_code=403, detail="This action is not permitted.")
            outcome = EXECUTORS[action_type](recommendation)
            return audit_and_store(outcome, RecommendationStatus.EXECUTED)


# --- API ---

router = APIRouter(prefix="/v1/recommendations", dependencies=[Depends(require_access)])


@router.post("/{recommendation_id}/decision")
def post_decision(
    request: Request,
    body: DecisionRequest,
    recommendation_id: str = Path(pattern=RECOMMENDATION_ID),
    store: RecommendationStore = Depends(get_recommendation_store),
    audit: AuditLog = Depends(get_audit_log),
) -> Recommendation:
    return decide(store, audit, recommendation_id, body, datetime.now(config.LOCAL_TZ), request.state.request_id)
