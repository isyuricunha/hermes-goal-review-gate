"""Coordinator unit tests and real native GoalManager/shell quality-gate integration."""
from pathlib import Path
from types import SimpleNamespace
import json
import os
import shlex
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from test_compat import load_plugin
from hermes_cli import goals

plugin = load_plugin()
gate = plugin.gate_check


def verdict(status="approved", findings=None, evidence=None):
    return json.dumps({"status": status, "findings": findings if findings is not None else [], "evidence": evidence if evidence is not None else ["Inspected the deliverable"]})


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.workspace = self.base / "workspace"
        self.workspace.mkdir()
        self.state = goals.GoalState(goal="Verify the artifact", created_at=123.0)
        self.ctx = Mock()
        self.ctx.state.data_dir = self.base / "state"
        self.ctx.fork_origin.return_value = ""
        self.ctx.in_delegated_child.return_value = False
        self.ctx.session_cwd.return_value = str(self.workspace)
        self.ctx.has_capability.return_value = True
        self.ctx.get_config.return_value = False
        self.c = plugin.Coordinator(self.ctx, load_goal=lambda sid: self.state if sid == "session" else None)
        self.key = plugin.binding("session", self.state)
        self.state.gates = [goals.GoalGate(command=self.c.command(self.key))]
        self.handle = SimpleNamespace(done=False, outcome="ok", result=verdict(), actions=("read_file",), cancel=Mock())
        def wait(timeout):
            self.handle.done = True
            return True
        self.handle.wait = wait

    def prepare(self):
        self.c.before(session_id="session", turn_id="turn")
        self.assertIn("session", self.c.reviews)

    def observed(self, status="ok", origin="plugin_fork:goal-review-gate", payload=None):
        self.ctx.fork_origin.return_value = origin
        self.c.observe(session_id="session", tool_name="read_file", status=status, result=payload if payload is not None else '{"content":"artifact"}', tool_call_id="call-1", args={"path":"artifact"})
        self.ctx.fork_origin.return_value = ""

    def run_review(self, *, status="ok", origin="plugin_fork:goal-review-gate", result=None, outcome="ok", lease="token"):
        self.prepare()
        self.handle.result = result if result is not None else verdict()
        self.handle.outcome = outcome
        def fork(*args, **kwargs):
            kwargs["on_tool"]("read_file", {"path":"artifact"})
            self.observed(status=status, origin=origin)
            return self.handle
        self.ctx.fork_session.side_effect = fork
        self.c.after(session_id="session", turn_id="turn", assistant_response="work complete", side_question_token=lease)
        return gate.check(self.c.root, self.key, self.workspace, wait_seconds=3)

    def test_strict_verdict(self):
        self.assertEqual(plugin.review_result(verdict(), 1)[0], "approved")
        for raw, count in [(verdict(), 0), (verdict(findings=["error"]), 1), (verdict(evidence=[]), 1), ('not JSON', 1), ('{"status":"approved","findings":[],"evidence":[],"extra":1}', 1)]:
            self.assertEqual(plugin.review_result(raw, count)[0], "inconclusive")
        self.assertEqual(plugin.review_result(verdict("changes_required", ["missing test"]), 1)[0], "changes_required")

    def test_enrollment_uses_native_authorization_and_frozen_checker(self):
        self.state.gates.clear()
        message = self.c.enrollment("", session_id="session")
        self.assertIn("/goal gate add --freeze", message)
        self.assertIn(self.key, message)
        self.assertEqual(self.state.gates, [])  # plugin never bypasses native gate authorization
        self.ctx.has_capability.return_value = False
        self.assertIn("Grant", self.c.enrollment("", session_id="session"))

    def test_no_enrollment_means_no_inference(self):
        self.state.gates.clear()
        self.c.before(session_id="session", turn_id="turn")
        self.c.after(session_id="session", turn_id="turn", assistant_response="done", side_question_token="token")
        self.ctx.fork_session.assert_not_called()

    def test_success_is_single_use(self):
        self.assertEqual(self.run_review()[0], 0)
        self.assertEqual(gate.check(self.c.root, self.key, self.workspace, wait_seconds=0)[0], 1)
        self.assertEqual(self.ctx.fork_session.call_args.kwargs["tools"], ["read_file", "search_files"])
        self.assertNotIn("task", self.ctx.fork_session.call_args.kwargs)

    def test_tool_without_native_start_callback_does_not_count(self):
        self.prepare()
        def fork(*args, **kwargs):
            self.observed()
            return self.handle
        self.ctx.fork_session.side_effect = fork
        self.c.after(session_id="session", turn_id="turn", assistant_response="done", side_question_token="token")
        self.assertEqual(gate.check(self.c.root, self.key, self.workspace, wait_seconds=3)[0], 1)

    def test_pending_timeout_cannot_be_resurrected(self):
        self.prepare()
        review = self.c.reviews["session"]
        self.assertEqual(gate.check(self.c.root, self.key, self.workspace, wait_seconds=0)[0], 1)
        self.c._finish(review, "approved", "late", 1)
        self.assertEqual(gate.check(self.c.root, self.key, self.workspace, wait_seconds=0)[0], 1)

    def test_running_prior_review_fences_new_turn(self):
        self.prepare()
        review = self.c.reviews["session"]
        review.started = True
        review.handle = self.handle
        self.c.before(session_id="session", turn_id="next")
        self.assertTrue(review.cancel_requested)
        self.handle.cancel.assert_called_once()
        self.assertIs(self.c.reviews["session"], review)
        self.assertEqual(gate.check(self.c.root, self.key, self.workspace, wait_seconds=0)[0], 1)

    def test_worker_tools_do_not_count(self):
        self.assertEqual(self.run_review(origin="")[0], 1)

    def test_failed_tools_do_not_count(self):
        self.assertEqual(self.run_review(status="error")[0], 1)

    def test_cancelled_fork_cannot_approve(self):
        self.assertEqual(self.run_review(outcome="cancelled")[0], 1)

    def test_missing_lease_is_rejection(self):
        self.assertEqual(self.run_review(lease=None)[0], 1)
        self.ctx.fork_session.assert_not_called()

    def test_findings_reach_native_gate(self):
        code, text = self.run_review(result=verdict("changes_required", ["Fix the missing test"]))
        self.assertEqual(code, 1)
        self.assertIn("Fix the missing test", text)

    def test_changed_goal_contract_invalidates_review(self):
        self.prepare()
        self.state.subgoals.append("New criterion")
        self.c.after(session_id="session", turn_id="turn", assistant_response="done", side_question_token="token")
        self.assertEqual(gate.check(self.c.root, self.key, self.workspace, wait_seconds=0)[0], 1)
        self.ctx.fork_session.assert_not_called()

    def test_stale_binding_invalidated(self):
        self.prepare()
        self.state.created_at += 1
        self.c.before(session_id="session", turn_id="other")
        self.assertEqual(gate.check(self.c.root, self.key, self.workspace, wait_seconds=0)[0], 1)

    def test_next_turn_invalidates_approval_and_late_settlement(self):
        self.prepare()
        old = self.c.reviews["session"]
        self.c._finish(old, "approved", "ok", 1)
        self.c.before(session_id="session", turn_id="new")
        self.c._finish(old, "approved", "ok", 1)
        self.assertEqual(gate.check(self.c.root, self.key, self.workspace, wait_seconds=0)[0], 1)

    def test_wrong_workspace_fails_closed(self):
        self.prepare()
        self.c._finish(self.c.reviews["session"], "approved", "ok", 1)
        self.assertEqual(gate.check(self.c.root, self.key, self.base, wait_seconds=0)[0], 1)

    def test_expired_or_dead_process_fails_closed(self):
        self.prepare()
        review = self.c.reviews["session"]
        self.c._finish(review, "approved", "ok", 1)
        self.assertEqual(gate.check(self.c.root, self.key, self.workspace, clock=lambda: time.time()+100)[0], 1)
        self.c.before(session_id="session", turn_id="next")
        review = self.c.reviews["session"]
        self.c._finish(review, "approved", "ok", 1)
        with gate.locked(self.c.root, self.key) as path:
            value = gate.read(path); value["process"] = "invalid"; gate.write(path, value)
        self.assertEqual(gate.check(self.c.root, self.key, self.workspace)[0], 1)

    def test_receipt_symlink_refused(self):
        self.c.root.mkdir(parents=True, mode=0o700)
        outside = self.base / "outside"; outside.write_text("keep")
        (self.c.root/(self.key+".json")).symlink_to(outside)
        with self.assertRaises(OSError):
            gate.check(self.c.root,self.key,self.workspace,wait_seconds=0)
        self.assertEqual(outside.read_text(), "keep")

    def test_native_goal_manager_gate_blocks_judge_and_allows_approved(self):
        # Real production GoalManager, actual native subprocess and frozen checker.
        # Only the provider judge and database persistence are mocked.
        from importlib import import_module
        manager_module = import_module(goals.GoalManager.__module__)
        with patch.object(manager_module, "load_goal", return_value=self.state), patch.object(manager_module, "save_goal"), patch.object(manager_module, "_gate_workspace", return_value=(str(self.workspace), None)), patch.object(manager_module, "judge_goal", return_value=("done", "native judge approved", False, None, False)) as judge:
            manager=goals.GoalManager("session")
            self.state.gates[0].frozen={str(self.c.script):manager_module.freeze_digest(str(self.c.script),str(self.workspace),adding=True)}
            self.prepare(); self.c._finish(self.c.reviews["session"],"changes_required","Missing artifact",1)
            first=manager.evaluate_after_turn("claimed done")
            self.assertEqual(first["verdict"],"gate_failed")
            self.assertIn("Missing artifact",first["continuation_prompt"])
            judge.assert_not_called()
            self.c.before(session_id="session",turn_id="second")
            self.c._finish(self.c.reviews["session"],"approved","ok",1)
            second=manager.evaluate_after_turn("fixed")
            self.assertEqual(second["status"],"done")
            judge.assert_called_once()

if __name__ == "__main__":
    unittest.main()
