"""Reminders Engine 2.0: uniform hybrid decision layer.

The engine is deliberately side-effect free.  It reads a message/transcript,
bounded context metadata and (optionally) a validated LLM proposal, then returns
an immutable decision.  Persistence, reminders and notifications stay in the
existing profile Task Memory; the LLM never writes to SQLite and never sends a
Telegram message.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict, replace
import os
import re
import time

from journal_nlp import Temporal, action_text, classify, normalize, temporal

DECISIONS = (
    "IGNORE",
    "CREATE_TASK",
    "UPDATE_TASK",
    "COMPLETE_TASK",
    "CANCEL_TASK",
    "DEFER_DECISION",
)
EXECUTORS = ("OWNER", "COUNTERPART", "JOINT", "THIRD_PARTY", "UNKNOWN")
LEGACY_TO_EXECUTOR = {
    "owner": "OWNER",
    "peer": "COUNTERPART",
    "counterpart": "COUNTERPART",
    "joint": "JOINT",
    "third_party": "THIRD_PARTY",
    "unknown": "UNKNOWN",
}
EXECUTOR_TO_LEGACY = {
    "OWNER": "owner",
    "COUNTERPART": "peer",
    "JOINT": "joint",
    "THIRD_PARTY": "third_party",
    "UNKNOWN": "unknown",
}
DEFER_TTL = 1800  # seconds; silent, bounded candidate lifetime
MAX_TEXT = 6000


@dataclass(frozen=True)
class EngineDecision:
    decision: str = "IGNORE"
    intent: str = "conversation"
    executor: str = "UNKNOWN"
    action: str = ""
    temporal: Temporal = field(default_factory=Temporal)
    reason_code: str = "NO_ACTION"
    confidence: float = 0.0
    source_type: str = "text"
    role: str = "peer"
    defer_until: int | None = None
    requires_confirmation: bool = False
    candidates: tuple = ()
    metadata: dict = field(default_factory=dict)

    @property
    def assignee(self):
        """Legacy lower-case field used by existing Task Memory rows."""
        return EXECUTOR_TO_LEGACY.get(self.executor, "unknown")

    @property
    def actionable(self):
        return self.decision == "CREATE_TASK"

    @property
    def silent_candidate(self):
        return self.decision == "DEFER_DECISION"

    def to_dict(self, *, include_text=True):
        value = {
            "decision": self.decision,
            "intent": self.intent,
            "executor": self.executor,
            "action": self.action if include_text else "",
            "temporal": asdict(self.temporal),
            "reason_code": self.reason_code,
            "confidence": round(float(self.confidence), 4),
            "source_type": self.source_type,
            "role": self.role,
            "defer_until": self.defer_until,
            "requires_confirmation": self.requires_confirmation,
            "candidates": list(self.candidates),
            "metadata": dict(self.metadata) if include_text else {},
        }
        return value


def _executor(base, text, role, exclusion_reason=None):
    """Executor is never defaulted to OWNER without linguistic evidence."""
    if getattr(base, "intent", "") == "third_party":
        return "THIRD_PARTY"
    assignee = getattr(base, "assignee", "unknown")
    if assignee == "third_party":
        return "THIRD_PARTY"
    if exclusion_reason in ("THIRD_PARTY_OBLIGATION",):
        return "THIRD_PARTY"
    t = normalize(text)
    if re.search(
        r"\b(?:он|она|они|ему|ей|им|петя|вася)\b(?:\s+[а-яёa-z0-9:-]+){0,6}\s+"
        r"(?:долж\w*|обязан\w*|собира\w*|планир\w*|хочет|хотят|обещ\w*|пообещ\w*|"
        r"решил\w*|говорит|сказал[аи]?|нужно|надо|необходимо|следует|"
        r"будет|будут|сделает|сделают|отправит|отправят|позвонит|позвонят|подготовит)\b",
        t,
    ):
        return "THIRD_PARTY"
    mapped = LEGACY_TO_EXECUTOR.get(assignee)
    if mapped:
        return mapped
    if role == "peer" and getattr(base, "intent", "") in ("instruction", "request", "explicit_reminder"):
        return "OWNER"
    if role == "owner" and getattr(base, "intent", "") in ("instruction", "request", "delegation"):
        return "COUNTERPART"
    if role == "owner" and getattr(base, "intent", "") == "commitment":
        return "OWNER"
    if role == "peer" and getattr(base, "intent", "") == "commitment":
        return "COUNTERPART"
    return "UNKNOWN"


def _classify_base(text, role, confirmed, stamp, zone):
    from memory_eligibility import exclusion

    reason = exclusion(text)
    base = classify(text, role, confirmed)
    return base, reason


def _map_decision(base, exclusion_reason, text, role, stamp, zone, source_type, confirmed):
    when = temporal(text, stamp, zone)
    reason = exclusion_reason or getattr(base, "reason", "") or getattr(base, "intent", "").upper()
    if not reason:
        reason = "NO_ACTION"
    if base.decision == "create":
        decision = "CREATE_TASK"
    elif base.decision == "suggest":
        decision = "DEFER_DECISION"
    elif base.decision == "context":
        if base.intent == "cancel":
            decision = "CANCEL_TASK"
        elif base.intent == "complete":
            decision = "COMPLETE_TASK"
        elif base.intent in ("reschedule", "confirmation"):
            decision = "UPDATE_TASK"
        else:
            decision = "IGNORE"
    else:
        decision = "IGNORE"
    # Hard safety exclusions always win, including over a learned/LLM proposal.
    # Explicit owned responsibility ("мне поручили…", "беру на себя") is the
    # only documented exception already approved in the 2.5.x eligibility gate.
    owned = (
        role == "owner"
        and base.decision == "create"
        and getattr(base, "reason", "") in {"EXPLICIT_RESPONSIBILITY", "OWNED_DELIVERABLE"}
        and exclusion_reason in {
            "PAST_NARRATION_NO_INDEPENDENT_ACTION", "PRESENT_OR_PAST_REPORT",
            "NO_FUTURE_COMMITMENT",
        }
    )
    if exclusion_reason and not owned:
        decision = "IGNORE"
    if owned:
        reason = base.reason
    executor = _executor(base, text, role, exclusion_reason)
    needs_confirmation = decision == "DEFER_DECISION" or (
        decision == "CREATE_TASK" and when.precision in ("unknown",)
    )
    defer_until = int(stamp) + DEFER_TTL if decision == "DEFER_DECISION" else None
    body = action_text(text, when) if decision in ("CREATE_TASK", "DEFER_DECISION", "UPDATE_TASK") else ""
    return EngineDecision(
        decision=decision,
        intent=base.intent,
        executor=executor,
        action=body,
        temporal=when,
        reason_code=reason,
        confidence=float(base.confidence or 0.0),
        source_type=source_type,
        role=role,
        defer_until=defer_until,
        requires_confirmation=needs_confirmation,
        metadata={
            "legacy_decision": base.decision,
            "legacy_assignee": getattr(base, "assignee", "unknown"),
            "confirmed": bool(confirmed),
            "owned_responsibility": owned,
        },
    )


def _llm_context(text, role, stamp, zone, tasks=None):
    return {
        "messages": [{
            "ref": "m1",
            "role": "peer" if role == "peer" else "owner",
            "text": text[:1200],
        }],
        "allowed_refs": ["m1"],
        "task_refs": [v.get("ref") for v in (tasks or []) if v.get("ref")],
        "tasks": [
            {"ref": v.get("ref"), "action": (v.get("action") or "")[:300], "status": v.get("status", "")}
            for v in (tasks or []) if v.get("ref")
        ],
        "timezone": zone,
        "source_timestamp": int(stamp),
    }


def _llm_eligible(rule):
    """Only ambiguous/deferred/soft-conversational cases may consult the LLM."""
    if rule.decision == "DEFER_DECISION":
        return True
    if rule.decision == "IGNORE" and rule.reason_code in {
        "UNCERTAIN_INTENTION", "UNCONFIRMED_COMMITMENT", "NON_COMMITTAL_RESPONSE",
        "CONVERSATIONAL_NON_OBLIGATION_V4", "NO_ACTION", "QUESTION_OR_INFO_REQUEST",
        "UNASSIGNED_NECESSITY", "VAGUE_FUTURE_ACTION",
    }:
        return True
    return False


def _merge_llm(rule, value, text, role, stamp, zone, source_type):
    """Validate and conservatively merge a structured LLM proposal.

    The proposal can only reference the provided message text; hard exclusions
    remain binding.  No persistence or notification occurs here.
    """
    from memory_eligibility import exclusion

    if not isinstance(value, dict):
        raise ValueError("LLM_OUTPUT_INVALID")
    decision = value.get("decision")
    if decision not in DECISIONS:
        raise ValueError("LLM_DECISION_INVALID")
    executor = value.get("executor", "UNKNOWN")
    if executor not in EXECUTORS:
        raise ValueError("LLM_EXECUTOR_INVALID")
    action = value.get("action")
    when_expr = value.get("temporal_expression")
    if action is not None:
        if not isinstance(action, str) or not 0 < len(action) <= 512 or action not in text:
            raise ValueError("LLM_ACTION_NOT_QUOTED")
    if when_expr is not None:
        if not isinstance(when_expr, str) or not 0 < len(when_expr) <= 160 or when_expr not in text:
            raise ValueError("LLM_TEMPORAL_NOT_QUOTED")
    refs = value.get("source_refs")
    if not isinstance(refs, list) or not refs or any(ref != "m1" for ref in refs):
        raise ValueError("LLM_SOURCE_REFS_INVALID")
    if value.get("requires_confirmation") is not True:
        raise ValueError("LLM_CONFIRMATION_REQUIRED")
    if value.get("task_ref") not in (None,):
        raise ValueError("LLM_TASK_REF_UNAVAILABLE")
    # Hard safety exclusions cannot be overridden by the model.
    hard = exclusion(text)
    if hard:
        return replace(rule, reason_code=hard, metadata={**rule.metadata, "llm_status": "rejected_hard_exclusion"})
    if decision in ("IGNORE",):
        return EngineDecision(
            decision="IGNORE",
            intent="conversation",
            executor=executor,
            action="",
            temporal=Temporal(),
            reason_code="LLM_NO_ACTION",
            confidence=float(value.get("confidence", 0.7) or 0.7),
            source_type=source_type,
            role=role,
            metadata={**rule.metadata, "llm_status": "accepted"},
        )
    if decision == "DEFER_DECISION":
        return replace(
            rule,
            decision="DEFER_DECISION",
            executor=executor,
            reason_code=value.get("reason_code") or rule.reason_code,
            defer_until=int(stamp) + DEFER_TTL,
            requires_confirmation=True,
            metadata={**rule.metadata, "llm_status": "accepted_defer"},
        )
    if decision in ("UPDATE_TASK", "COMPLETE_TASK", "CANCEL_TASK"):
        # Without a linked task evidence the engine keeps it as a deferred
        # context fragment rather than inventing a target.
        return replace(
            rule,
            decision="DEFER_DECISION",
            intent={"UPDATE_TASK": "reschedule", "COMPLETE_TASK": "complete", "CANCEL_TASK": "cancel"}[decision],
            executor=executor,
            reason_code="LLM_CONTEXT_LINK_REQUIRED",
            defer_until=int(stamp) + DEFER_TTL,
            requires_confirmation=True,
            metadata={**rule.metadata, "llm_status": "accepted_needs_link"},
        )
    if decision == "CREATE_TASK":
        if not action:
            raise ValueError("LLM_ACTION_REQUIRED")
        # Conservative hybrid rule: the model may resolve an already-deferred
        # candidate, but it can never turn a deterministic IGNORE into a task.
        if rule.decision == "IGNORE":
            return replace(
                rule,
                metadata={**rule.metadata, "llm_status": "rejected_would_promote_ignore"},
            )
        when = temporal(text, stamp, zone)
        # Never invent a deadline that was not in the source text.
        if when_expr is not None:
            when = temporal(when_expr, stamp, zone)
        return EngineDecision(
            decision="CREATE_TASK",
            intent=value.get("intent") or "request",
            executor=executor,
            action=action_text(action, when),
            temporal=when,
            reason_code=value.get("reason_code") or "LLM_CREATE",
            confidence=0.9,
            source_type=source_type,
            role=role,
            requires_confirmation=False,
            metadata={**rule.metadata, "llm_status": "accepted_create"},
        )
    return rule


def decide(
    text,
    role="peer",
    stamp=None,
    zone="Europe/Moscow",
    *,
    confirmed=False,
    source_type="text",
    advisor=None,
    tasks=None,
    _typo_guard=True,
):
    """Return one side-effect-free EngineDecision for a single message.

    ``advisor`` is an optional sync/async-not-supported callable or object with
    ``infer(context, deadline)`` that returns a validated proposal dict.  It is
    only consulted for ambiguous/deferred cases and all failures fall back to
    deterministic rules.
    """
    stamp = int(time.time()) if stamp is None else int(stamp)
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
        return EngineDecision(reason_code="NO_ACTION_TEXT", source_type=source_type, role=role)
    if text.strip().startswith("/"):
        return EngineDecision(reason_code="NO_ACTION_TEXT", source_type=source_type, role=role)
    result = _decide_impl(text, role, stamp, zone, confirmed=confirmed,
                          source_type=source_type, advisor=advisor, tasks=tasks)
    if (
        _typo_guard
        and result.decision == "IGNORE"
        and result.reason_code in {"CONVERSATION", "NO_ACTION", "NO_ACTION_TEXT"}
    ):
        from memory_typo import repair

        repaired, changed = repair(text)
        if changed:
            alternate = _decide_impl(repaired, role, stamp, zone, confirmed=confirmed,
                                     source_type=source_type, advisor=advisor, tasks=tasks)
            if alternate.decision in ("CREATE_TASK", "DEFER_DECISION"):
                return replace(
                    alternate,
                    metadata={**alternate.metadata, "typo_repaired": True,
                              "original_reason": result.reason_code},
                )
    return result


def _decide_impl(
    text,
    role,
    stamp,
    zone,
    *,
    confirmed=False,
    source_type="text",
    advisor=None,
    tasks=None,
):
    """Deterministic implementation behind decide() plus optional advisor."""
    stamp = int(time.time()) if stamp is None else int(stamp)
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
        return EngineDecision(reason_code="NO_ACTION_TEXT", source_type=source_type, role=role)
    if text.strip().startswith("/"):
        return EngineDecision(reason_code="NO_ACTION_TEXT", source_type=source_type, role=role)
    base, exclusion_reason = _classify_base(text, role, confirmed, stamp, zone)
    rule = _map_decision(base, exclusion_reason, text, role, stamp, zone, source_type, confirmed)
    rule = replace(rule, metadata={**rule.metadata, "llm_status": "not_used"})
    if advisor is None:
        advisor = default_advisor()
    if advisor is not None and _llm_eligible(rule):
        try:
            context = _llm_context(text, role, stamp, zone, tasks)
            if hasattr(advisor, "infer"):
                # LocalProvider.infer is async; synchronous production callers
                # use the sync bridge below, while tests may pass a sync mock.
                import inspect
                if inspect.iscoroutinefunction(getattr(advisor, "infer")):
                    raise ValueError("ASYNC_ADVISOR_REQUIRES_BRIDGE")
                value = advisor.infer(context, time.time() + 5)
            elif callable(advisor):
                value = advisor(context)
            else:
                raise ValueError("ADVISOR_INVALID")
            if not isinstance(value, dict):
                raise ValueError("LLM_OUTPUT_INVALID")
            from reminders_llm import validate_proposal
            value = validate_proposal(value, context)
            rule = _merge_llm(rule, value, text, role, stamp, zone, source_type)
        except Exception as error:
            # Never leak message text or provider details into diagnostics.
            code = "LLM_FALLBACK"
            if isinstance(error, ValueError):
                code = "LLM_INVALID_FALLBACK"
            rule = replace(rule, metadata={**rule.metadata, "llm_status": code})
    return rule


def decide_many(
    text,
    role="peer",
    stamp=None,
    zone="Europe/Moscow",
    *,
    confirmed=False,
    source_type="text",
    advisor=None,
    tasks=None,
):
    """Segmented multi-task extraction with the same admission contract."""
    from memory_multitask import segments

    stamp = int(time.time()) if stamp is None else int(stamp)
    if not isinstance(text, str):
        return [decide(text, role, stamp, zone, confirmed=confirmed, source_type=source_type,
                       advisor=advisor, tasks=tasks)]
    parts = segments(text)
    if not parts:
        return []
    ambiguous = any(part.binding == "ambiguous" for part in parts) and len(parts) > 1
    results = []
    for part in parts:
        if not isinstance(part.text, str):
            results.append(EngineDecision(reason_code="NO_ACTION_TEXT", source_type=source_type, role=role))
            continue
        value = decide(
            part.text, role, stamp, zone, confirmed=confirmed, source_type=source_type,
            advisor=advisor, tasks=tasks,
        )
        if ambiguous:
            when = replace(value.temporal, due=None, end=None, precision="unknown",
                           label="Уточни, к какому действию относится время")
            value = replace(value, temporal=when)
        value = replace(value, metadata={**value.metadata, "temporal_binding": part.binding})
        results.append(value)
    return results


_ADVISOR = None
_ADVISOR_CHECKED = False


def default_advisor():
    """Return an opt-in LLM advisor, or None (rules-only safe default).

    External providers are never enabled silently: both the mode and explicit
    consent environment variables are required.  The default production path
    keeps using the local rules and the existing validated shadow intelligence.
    """
    global _ADVISOR, _ADVISOR_CHECKED
    if _ADVISOR_CHECKED:
        return _ADVISOR
    _ADVISOR_CHECKED = True
    mode = os.environ.get("JOURNAL_REMINDERS_LLM_MODE", "disabled").strip().lower()
    if mode in ("", "0", "off", "disabled", "baseline"):
        _ADVISOR = None
        return None
    try:
        from reminders_llm import configured_advisor
        _ADVISOR = configured_advisor(mode)
    except Exception:
        _ADVISOR = None
    return _ADVISOR


def reset_advisor_cache():
    global _ADVISOR, _ADVISOR_CHECKED
    _ADVISOR = None
    _ADVISOR_CHECKED = False
