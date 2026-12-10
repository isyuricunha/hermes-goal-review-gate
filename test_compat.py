"""Native plugin registration contract (no inference)."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


def load_plugin():
    name = "goal_review_gate_test"
    if name in sys.modules:
        return sys.modules[name]
    path = Path(__file__).resolve().parent / "__init__.py"
    spec = importlib.util.spec_from_file_location(name, path, submodule_search_locations=[str(path.parent)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class CompatibilityTests(unittest.TestCase):
    def test_registers_real_native_hooks(self):
        plugin = load_plugin()
        with tempfile.TemporaryDirectory() as tmp:
            ctx = Mock()
            ctx.state.data_dir = Path(tmp)
            plugin.register(ctx)
            self.assertEqual({c.args[0] for c in ctx.register_hook.call_args_list}, {"pre_llm_call", "post_llm_call", "post_tool_call"})
            self.assertEqual(ctx.register_command.call_args.args[0], "goal-review-gate")
            self.assertEqual(ctx.register_auxiliary_task.call_args.args[0], "goal_review_gate")

    def test_refuses_runtime_without_hooks(self):
        plugin = load_plugin()
        ctx = Mock()
        with patch("hermes_cli.plugins.VALID_HOOKS", {"pre_verify"}):
            with self.assertRaisesRegex(RuntimeError, "native Hermes 1.0"):
                plugin.register(ctx)
        ctx.register_hook.assert_not_called()
