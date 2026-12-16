"""Side-effect-free Shadow Mode for Reminders Engine 2.0.

Shadow Mode runs the deterministic rule snapshot next to the hybrid engine and
records only aggregate counters (no message text, IDs, actions or reasons).
It never writes tasks, queues or notifications.  The historical 2.5.5.2 vs
2.5.6 corpus comparison is produced separately by qa/shadow_256.py.
"""

from __future__ import annotations

import os
import time

from journal_nlp import classify_rules, normalize
from memory_eligibility import exclusion
from reminders_engine import EngineDecision, decide


def baseline_rules_decision(text, role, stamp, zone, source_type="text"):
    """Deterministic rules-only snapshot used as the shadow baseline."""
    from journal_nlp import Temporal, action_text, temporal

    if not isinstance(text, str) or not text.strip() or text.strip().startswith("/"):
        return EngineDecision(reason_code="NO_ACTION_TEXT", source_type=source_type, role=role)
    when = temporal(text, stamp, zone)
    reason = exclusion(text)
    if reason:
        return EngineDecision(temporal=when, reason_code=reason, source_type=source_type, role=role)
    raw = classify_rules(text, role)
    if raw.decision == "create":
        mode = "CREATE_TASK"
    elif raw.decision == "suggest":
        mode = "DEFER_DECISION"
    elif raw.decision == "context":
        mode = {"cancel": "CANCEL_TASK", "complete": "COMPLETE_TASK"}.get(raw.intent, "UPDATE_TASK")
    else:
        return EngineDecision(
            intent=raw.intent, temporal=when,
            reason_code=raw.reason or raw.intent.upper() or "NO_ACTION",
            source_type=source_type, role=role,
        )
    return EngineDecision(
        decision=mode,
        intent=raw.intent,
        executor={
            "owner": "OWNER", "peer": "COUNTERPART", "joint": "JOINT",
            "third_party": "THIRD_PARTY", "unknown": "UNKNOWN",
        }.get(raw.assignee, "UNKNOWN"),
        action=action_text(text, when) if mode in ("CREATE_TASK", "DEFER_DECISION") else "",
        temporal=when,
        reason_code=raw.reason or "RULES_" + raw.intent.upper(),
        confidence=raw.confidence,
        source_type=source_type,
        role=role,
        defer_until=int(stamp) + 1800 if mode == "DEFER_DECISION" else None,
        requires_confirmation=mode == "DEFER_DECISION",
    )


def shadow_decide(text, role="peer", stamp=None, zone="Europe/Moscow", *,
                  source_type="text", candidate=None):
    """Return candidate vs rules snapshot; guarantees no side effects."""
    stamp = int(time.time()) if stamp is None else int(stamp)
    baseline = baseline_rules_decision(text, role, stamp, zone, source_type)
    if candidate is None:
        candidate = decide(text, role, stamp, zone, source_type=source_type)
    changed = candidate.decision != baseline.decision or candidate.executor != baseline.executor
    return {
        "baseline": baseline.decision,
        "candidate": candidate.decision,
        "baseline_executor": baseline.executor,
        "candidate_executor": candidate.executor,
        "changed": bool(changed),
    }


def enabled():
    return os.environ.get("JOURNAL_REMINDERS_SHADOW", "1") != "0"


def record(memory, owner, text, role, stamp, zone, candidate):
    """Record aggregate-only shadow comparison counters in profile diagnostics."""
    if not enabled():
        return None
    try:
        value = shadow_decide(text, role, stamp, zone, candidate=candidate)
        memory.diag_increment(owner, "shadow_compared", 1)
        if value["changed"]:
            memory.diag_increment(owner, "shadow_changed", 1)
        memory.diag_increment(owner, "shadow_candidate_" + value["candidate"], 1)
        memory.diag_increment(owner, "shadow_baseline_" + value["baseline"], 1)
        return value
    except Exception:
        return None


def summary(memory, owner):
    data = memory.diagnostics(owner)
    return {k: v for k, v in data.items() if k.startswith("shadow_")}
