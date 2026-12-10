"""The legacy gate must never pretend an unsupported observer is an acceptance gate."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location("legacy_goal_gate", Path(__file__).with_name("__init__.py"))
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)

class CompatibilityTests(unittest.TestCase):
    def test_refuses_missing_synchronous_hook(self):
        ctx = Mock()
        with patch("hermes_cli.plugins.VALID_HOOKS", {"pre_verify", "post_auxiliary_call"}):
            with self.assertRaisesRegex(RuntimeError, "synchronous pre_goal_completion"):
                plugin.register(ctx)
        ctx.register_hook.assert_not_called()
    def test_legacy_hook_is_registered_only_when_present(self):
        ctx = Mock()
        with patch("hermes_cli.plugins.VALID_HOOKS", {"pre_goal_completion"}):
            plugin.register(ctx)
        ctx.register_hook.assert_called_once_with("pre_goal_completion", plugin.review_goal_completion)
