"""Verify /goal DONE candidates with an independent, tool-using /review subagent.

This plugin never marks a goal complete by itself. It returns an approval or
concrete findings to the native pre_goal_completion hook, which owns the
continuation and persistence decision.
"""

from __future__ import annotations

import json
import logging
from typing import Any

logger = logging.getLogger(__name__)

REVIEW_ITERATIONS = 20
_REVIEW_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "status": {"type": "string", "enum": ["approved", "changes_required", "inconclusive"]},
        "findings": {"type": "array", "items": {"type": "string"}, "maxItems": 12},
        "evidence": {"type": "array", "items": {"type": "string"}, "maxItems": 12},
    },
    "required": ["status", "findings", "evidence"],
}


def _pause(message: str) -> dict[str, str]:
    return {"action": "pause", "feedback": message[:2000]}


def _result_to_directive(response: Any) -> dict[str, str]:
    """Fail closed on missing, truncated, or unvalidated reviewer responses."""
    if not isinstance(response, dict) or response.get("error"):
        return _pause("The independent review could not start.")
    results = response.get("results")
    if not isinstance(results, list) or len(results) != 1 or not isinstance(results[0], dict):
        return _pause("The independent review did not return one complete result.")
    result = results[0]
    if (result.get("status") != "completed" or result.get("truncated")
            or result.get("schema_valid") is not True):
        return _pause("The independent review failed, exhausted its budget, or returned invalid structured output.")

    try:
        try:
            from agent.subagents.output_schema import extract_json_candidate
        except ImportError:
            from tools.delegation_output_schema import extract_json_candidate
        data = json.loads(extract_json_candidate(str(result.get("summary") or "")))
    except (ImportError, TypeError, ValueError):
        return _pause("The independent review returned unreadable findings.")
    if not isinstance(data, dict):
        return _pause("The independent review result was not an object.")

    status = data.get("status")
    findings = data.get("findings")
    evidence = data.get("evidence")
    if (status not in {"approved", "changes_required", "inconclusive"}
            or not isinstance(findings, list) or not isinstance(evidence, list)
            or any(not isinstance(s, str) for s in findings + evidence)):
        return _pause("The independent review result did not satisfy its contract.")

    findings = [s.strip()[:650] for s in findings[:12] if s.strip()]
    evidence = [s.strip()[:500] for s in evidence[:12] if s.strip()]
    if status == "approved":
        trace = result.get("tool_trace")
        observed = (
            isinstance(trace, list)
            and any(
                isinstance(item, dict)
                and item.get("status") == "ok"
                and item.get("tool") not in {"todo_list", "memory", "delegate_task"}
                for item in trace
            )
        )
        if findings or not evidence or not observed:
            return _pause("The reviewer did not supply independent tool-backed evidence for approval.")
        return {"action": "approve", "feedback": "; ".join(evidence)[:1500]}

    if status == "changes_required" and findings:
        trace = result.get("tool_trace")
        verified_with_tools = isinstance(trace, list) and any(
            isinstance(item, dict) and item.get("status") == "ok"
            and item.get("tool") not in {"todo_list", "memory", "delegate_task"}
            for item in trace
        )
        if not evidence or not verified_with_tools:
            return _pause("The reviewer reported problems without independent tool-backed evidence.")
        lines = ["Independent reviewer found problems requiring correction:"]
        lines.extend(f"- {item}" for item in findings)
        if evidence:
            lines.append("Evidence:")
            lines.extend(f"- {item}" for item in evidence)
        return {"action": "continue", "feedback": "\n".join(lines)[:4500]}

    return _pause(
        "The reviewer could not establish completion."
        + (" Evidence: " + "; ".join(evidence)[:1200] if evidence else "")
    )


def review_goal_completion(
    *, goal: str = "", contract: str = "", subgoals: Any = None,
    last_response: str = "", parent_agent: Any = None,
    session_id: str = "", **_kwargs: Any,
) -> dict[str, str]:
    """Run exactly one synchronous review only after the native judge proposes DONE."""
    if parent_agent is None or getattr(parent_agent, "session_id", None) != session_id:
        return _pause("The original agent session is unavailable for an independent review.")

    try:
        from agent.review_engine import (
            _load_review_credentials_cfg,
            build_review_task,
            collect_parent_loaded_skills,
            snapshot_recent_messages,
        )
        from tools.delegate_tool import delegate_task

        history = getattr(parent_agent, "_session_messages", None) or []
        snapshot = snapshot_recent_messages(history, limit=6)
        if not snapshot:
            snapshot = [
                {"role": "user", "text": str(goal)[:4000]},
                {"role": "assistant", "text": str(last_response)[:4000]},
            ]
        label, context = build_review_task(
            snapshot, loaded_skills=collect_parent_loaded_skills(parent_agent, history)
        )
        extra = "\n".join(
            "- " + str(item)[:650] for item in (subgoals or [])[:16] if item
        )
        context += (
            "\n\n--- Native /goal completion acceptance review ---\n"
            f"Goal:\n{str(goal)[:6000]}\n\n"
            f"Completion contract:\n{str(contract)[:5000] or '(none)'}\n\n"
            f"Additional criteria:\n{extra or '(none)'}\n\n"
            f"Primary agent's final claim:\n{str(last_response)[:4500]}\n\n"
            "Independently inspect the actual deliverable with the tools available. "
            "Do not accept claims of completion as proof. Do not modify files, "
            "commit, deploy, change configuration, or perform destructive actions. "
            "Use read-only inspection and non-mutating checks. "
            "Evaluate the entire stated goal and contract, not just code style. "
            "Return 'approved' only when real evidence supports every required outcome. "
            "Return 'changes_required' with concrete, actionable findings when you "
            "can demonstrate unmet requirements. Return 'inconclusive' when you "
            "cannot independently verify completion. The primary agent will "
            "receive your exact findings and try to fix them; do not fix them yourself."
        )
        raw = delegate_task(
            goal="Independently verify completion of the standing goal",
            context=context,
            background=False,
            max_iterations=REVIEW_ITERATIONS,
            output_schema=_REVIEW_SCHEMA,
            parent_agent=parent_agent,
            credentials_cfg=_load_review_credentials_cfg() or {},
        )
        return _result_to_directive(json.loads(raw))
    except Exception:
        logger.exception("goal-review-gate: independent review failed")
        return _pause("The independent review encountered an error; the goal was not approved.")


def register(ctx: Any) -> None:
    from hermes_cli.plugins import VALID_HOOKS
    if "pre_goal_completion" not in VALID_HOOKS:
        raise RuntimeError("Unsupported Hermes runtime: synchronous pre_goal_completion hook is unavailable")
    ctx.register_hook("pre_goal_completion", review_goal_completion)
