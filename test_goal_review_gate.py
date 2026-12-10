"""Unit checks for the standalone /goal completion review plugin."""

from __future__ import annotations

import importlib.util
import json
import sys
from types import ModuleType
from pathlib import Path
from unittest.mock import MagicMock, patch

import unittest


def plugin():
    path = Path(__file__).parent / "__init__.py"
    spec = importlib.util.spec_from_file_location("_goal_review_gate_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _result(status, findings=(), evidence=(), *, schema_valid=True, trace=None):
    return {
        "results": [{
            "status": "completed",
            "schema_valid": schema_valid,
            "truncated": False,
            "summary": json.dumps({
                "status": status, "findings": list(findings), "evidence": list(evidence),
            }),
            "tool_trace": trace if trace is not None else [{"tool": "read_file", "status": "ok"}],
        }]
    }


class LegacyReviewTests(unittest.TestCase):
    def setUp(self):
        self.plugin = plugin()

    def test_verified_approval(self):
        plugin = self.plugin
        directive = plugin._result_to_directive(_result("approved", evidence=["Observed correct artifact"]))
        assert directive["action"] == "approve"


    def test_approval_without_tools_or_evidence_fails_closed(self):
        plugin = self.plugin
        assert plugin._result_to_directive(
            _result("approved", evidence=["claimed"], trace=[])
        )["action"] == "pause"
        assert plugin._result_to_directive(_result("approved"))["action"] == "pause"


    def test_specific_review_findings_require_revision(self):
        plugin = self.plugin
        result = _result(
            "changes_required", findings=["SEO metadata missing"], evidence=["Checked index page"]
        )
        directive = plugin._result_to_directive(result)
        assert directive["action"] == "continue"
        assert "SEO metadata missing" in directive["feedback"]


    def test_unverifiable_review_pauses(self):
        plugin = self.plugin
        for status in ("inconclusive", "changes_required"):
            assert plugin._result_to_directive(_result(status))["action"] == "pause"


    def test_invalid_structured_output_pauses(self):
        plugin = self.plugin
        bad = _result("approved", evidence=["claimed"])
        bad["results"][0]["schema_valid"] = False
        assert plugin._result_to_directive(bad)["action"] == "pause"


    def test_legacy_wiring_calls_sync_review_with_bounded_budget(self):
        plugin = self.plugin
        parent = MagicMock()
        parent.session_id = "session1"
        parent._session_messages = []
        fake = _result("changes_required", findings=["Missing verification"], evidence=["Read project output and found no test result"])
        # The legacy delegate module was removed in Hermes 1.0. This is a
        # simulated legacy contract, not a native integration claim. Native
        # refusal is covered by test_compat.py.
        legacy_delegate = ModuleType("tools.delegate_tool")
        delegate = MagicMock(return_value=json.dumps(fake))
        legacy_delegate.delegate_task = delegate
        with patch.dict(sys.modules, {"tools.delegate_tool": legacy_delegate}), \
             patch("agent.review_engine.snapshot_recent_messages", return_value=[]), \
             patch("agent.review_engine.collect_parent_loaded_skills", return_value=[]), \
             patch("agent.review_engine.build_review_task", return_value=("Review", "review context")), \
             patch("agent.review_engine._load_review_credentials_cfg", return_value={"provider": "fake"}):
            decision = plugin.review_goal_completion(
                goal="Fix metadata", contract="Must verify output", last_response="All done",
                parent_agent=parent, session_id="session1",
            )
        assert decision["action"] == "continue"
        kwargs = delegate.call_args.kwargs
        assert kwargs["background"] is False
        assert kwargs["max_iterations"] == plugin.REVIEW_ITERATIONS
        assert kwargs["output_schema"]["type"] == "object"
        assert "Must verify output" in kwargs["context"]


    def test_different_session_never_reviewed(self):
        plugin = self.plugin
        parent = MagicMock()
        parent.session_id = "another-session"
        assert plugin.review_goal_completion(
            goal="Inspect", session_id="session1", parent_agent=parent
        )["action"] == "pause"
