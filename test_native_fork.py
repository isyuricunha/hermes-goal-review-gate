"""Real Hermes agent/fork/tool dispatch with a scripted, offline provider transport."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import json
import os
import shutil
import socket
import tempfile
import unittest

from hermes_cli import goals
from test_compat import load_plugin


def reply(content=None, calls=None):
    message = SimpleNamespace(role="assistant", content=content, tool_calls=calls, reasoning_content=None)
    return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="tool_calls" if calls else "stop")], model="test/model", usage=SimpleNamespace(prompt_tokens=900, completion_tokens=7, total_tokens=907))


def call(name, args):
    return SimpleNamespace(id="review-read-1", type="function", function=SimpleNamespace(name=name, arguments=json.dumps(args)))


class NativeForkTest(unittest.TestCase):
    def test_real_fork_inspects_file_and_native_gate_consumes_approval(self):
        from agent.runtime_cwd import set_session_cwd, reset_session_cwd
        from agent.side_question_lease import _leases
        from hermes_constants import set_hermes_home_override, reset_hermes_home_override
        from hermes_cli import plugins as pm
        from run_agent import AIAgent
        from tools.file_tools import READ_FILE_SCHEMA, SEARCH_FILES_SCHEMA
        plugin = load_plugin()
        with tempfile.TemporaryDirectory(prefix="goal-review-native-") as tmp:
            root = Path(tmp)
            home, work = root / "home", root / "work"
            installed = home / "plugins" / "goal-review-gate"
            installed.mkdir(parents=True)
            work.mkdir()
            artifact = work / "artifact.txt"
            artifact.write_text("expected-review-artifact\n")
            for name in ("__init__.py", "gate_check.py", "plugin.yaml"):
                shutil.copy2(Path(__file__).with_name(name), installed / name)
            (home / "config.yaml").write_text(json.dumps({"plugins":{"enabled":["goal-review-gate"],"entries":{"goal-review-gate":{"granted_capabilities":["llm.session_fork"],"fork_tools":["read_file","search_files"]}}}}))
            state = goals.GoalState(goal="Verify expected artifact", created_at=123.0)
            replies = [reply("The artifact is complete."), reply(calls=[call("read_file", {"path":str(artifact)})]), reply(json.dumps({"status":"approved","findings":[],"evidence":["Read expected-review-artifact"]}))]
            requests = []
            client = MagicMock()
            def completion(**kwargs):
                requests.append(kwargs)
                if not replies:
                    raise AssertionError("unexpected inference request")
                return replies.pop(0)
            client.chat.completions.create.side_effect = completion
            real_connect = socket.socket.connect
            def no_network(sock, address):
                if sock.family in (socket.AF_INET, socket.AF_INET6):
                    raise AssertionError("network forbidden in offline test")
                return real_connect(sock,address)
            token = set_hermes_home_override(str(home))
            cwd_token = set_session_cwd(str(work))
            manager = None
            try:
                with patch.dict(os.environ, {"HERMES_HOME":str(home),"TERMINAL_CWD":str(work)}), patch.object(socket.socket,"connect",no_network), patch.object(goals,"load_goal",return_value=state), patch("agent.title_generator.maybe_auto_title",return_value=None), patch("tools.schemas.get_tool_definitions",return_value=[{"type":"function","function":READ_FILE_SCHEMA},{"type":"function","function":SEARCH_FILES_SCHEMA}]), patch("tools.schemas.check_toolset_requirements",return_value={}), patch("agent.process_bootstrap.OpenAI",return_value=client), patch("agent.model_metadata.fetch_model_metadata",return_value={}):
                    pm.discover_plugins(force=True)
                    manager=pm.get_plugin_manager()
                    self.assertIn("goal-review-gate",manager._plugins)
                    loaded=manager._plugins["goal-review-gate"]
                    self.assertFalse(loaded.error,loaded.error)
                    coordinator=next(cb.__self__ for cb in manager._hooks["pre_llm_call"] if getattr(getattr(cb,"__self__",None),"script",None)==installed/"gate_check.py")
                    parent=AIAgent(api_key="offline-test-key",base_url="https://openrouter.ai/api/v1",model="test/model",quiet_mode=True,skip_context_files=True,skip_memory=True)
                    parent._cached_system_prompt="You are helpful."
                    parent.skip_background_review=True
                    key=plugin.binding(parent.session_id,state)
                    state.gates=[goals.GoalGate(command=coordinator.command(key))]
                    result=parent.run_conversation("Verify the artifact.")
                    self.assertEqual(result["final_response"],"The artifact is complete.")
                    # Native gate subprocess, not just a direct checker call.
                    ok, code, tail=goals.run_gate(state.gates[0],cwd=str(work))
                    self.assertTrue(ok,(code,tail))
                    self.assertEqual(len(requests),3)
                    self.assertFalse(replies)
                    self.assertIn("expected-review-artifact",str(requests[-1]["messages"]))
                    self.assertEqual(goals.run_gate(state.gates[0],cwd=str(work))[1],1)
            finally:
                if manager is not None:
                    manager.unload()
                _leases.clear()
                reset_session_cwd(cwd_token)
                reset_hermes_home_override(token)
