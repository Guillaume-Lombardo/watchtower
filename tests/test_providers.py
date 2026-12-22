"""Contrats des transports et parcours par rôle sans réseau ni session réelle."""
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import test_pipeline
from test_pipeline import fake_runner, wt
import codex_response

routing = wt.routing
MODEL = wt.CLAUDE_MODEL


def stream(*, tools=None, block="text", servers=None, model=MODEL):
    text = '```json\n{"decisions":[]}\n```'
    return "\n".join(map(json.dumps, [
        dict(type="system", subtype="init", model=model, tools=tools or [], mcp_servers=servers or []),
        dict(type="system", subtype="api_retry", attempt=1),
        dict(type="system", subtype="thinking_tokens"),
        dict(type="assistant", message=dict(model=model, content=[dict(type=block, text=text)])),
        dict(type="result", subtype="success", is_error=False, stop_reason="end_turn",
             modelUsage={model: {}}, result=text)]))


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {"CODEX_HOME": ""}))
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(wt, "provider_levels", return_value={}))
        self.enterContext(mock.patch.object(routing, "which", side_effect=lambda name: name))

    def test_web_permissions_schema_and_workdir(self):
        schema = wt.SCHEMAS / "research.schema.json"
        prompt = "données de recherche"
        payload = '{"items": []}'
        env = dict(PATH="/bin", CLAUDECODE="1", CLAUDE_CODE_ENTRYPOINT="x", CLAUDE_CODE_SSE_PORT="1")
        for provider, runner in wt.transports.RUNNERS.items():
            label = "research"
            output = json.dumps({"structured_output": json.loads(payload), "result": "autre"})
            if provider == "codex":
                (self.work / "research.codex.out").write_text(payload)
            with self.subTest(provider=provider), mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess(
                        [], 0, output, "")) as run:
                self.assertEqual(runner(prompt, self.work, label, schema, True, timeout=153), payload)
                cmd, = run.call_args.args
                args = run.call_args.kwargs
                self.assertEqual((args["input"], args["cwd"], args["timeout"]), (prompt, self.work, 153))
                self.assertEqual(args["env"], {"PATH": "/bin"})
                self.assertNotIn(prompt, cmd)
                self.assertTrue((self.work / f"research.{provider}.log").exists())
                if provider == "codex":
                    self.assertIn('web_search="live"', cmd)
                    self.assertIn("--ephemeral", cmd)
                    self.assertEqual(cmd[cmd.index("-s") + 1], "read-only")
                    self.assertEqual(cmd[cmd.index("-C") + 1], str(self.work))
                    self.assertEqual(cmd[cmd.index("--output-schema") + 1], str(schema))
                else:
                    for flag in ("--tools", "--allowedTools"):
                        self.assertEqual(cmd[cmd.index(flag) + 1], "WebSearch,WebFetch")
                    self.assertIn("--no-session-persistence", cmd)
                    self.assertEqual(cmd[cmd.index("--permission-mode") + 1], "dontAsk")
                    self.assertEqual(cmd[cmd.index("--json-schema") + 1], schema.read_text())

    def test_separate_clean_sessions_without_tools_or_files(self):
        for provider in wt.PROVIDERS:
            dirs = []
            result = stream() if provider == "claude" else '{"decisions":[]}'
            with mock.patch.dict(os.environ, {"UNRELATED": "privé"}), mock.patch.object(
                    subprocess, "run", return_value=subprocess.CompletedProcess([], 0, result)) as run:
                for label in ("synthesis", "verification-1"):
                    wt.structured("donnée @fichier", self.work, label, "verification", provider)
                    cmd, = run.call_args.args
                    args = run.call_args.kwargs
                    dirs.append(args["cwd"])
                    self.assertFalse(Path(dirs[-1]).exists())
                    self.assertNotIn("donnée", str(cmd))
                    self.assertNotIn("UNRELATED", args["env"])
                    self.assertEqual(args["stderr"], subprocess.DEVNULL)
                    if provider == "claude":
                        self.assertEqual(cmd[cmd.index("--tools") + 1], "")
                        self.assertNotIn("--json-schema", cmd)
                        self.assertNotIn("@fichier", args["input"])
                        for flag in ("--strict-mcp-config", "--restricted", "--safe-mode",
                                     "--disable-slash-commands", "--no-session-persistence"):
                            self.assertIn(flag, cmd)
                    else:
                        self.assertEqual(cmd[:3], [sys.executable, "-I", "-S"])
                        self.assertEqual(args["env"], {})
                        self.assertTrue(cmd[3].endswith("codex_response.py"))
            self.assertNotEqual(*dirs)
            self.assertFalse(list(self.work.iterdir()))

    def test_missing_isolation_is_fatal(self):
        for output in (stream(tools=["StructuredOutput"]), stream(servers=["mcp"]), stream(block="tool_use"),
                       stream(model="autre"), "{}", "illisible", ""):
            with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, output)), \
                    self.assertRaisesRegex(wt.PipelineError, "bloquée"):
                wt.structured("donnée", self.work, "synthesis", "claims", "claude")
        for provider in wt.PROVIDERS:
            with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "privé")), \
                    self.assertRaisesRegex(wt.PipelineError, "bloquée") as err:
                wt.structured("donnée", self.work, "synthesis", "claims", provider)
            self.assertNotIn("privé", str(err.exception))

    def test_nonstandard_or_unprotected_session_cannot_be_used(self):
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(self.work)}), \
                mock.patch.object(subprocess, "run", side_effect=AssertionError), self.assertRaises(wt.PipelineError):
            wt.structured("extrait", self.work, "synthesis", "claims", "codex")
        directory = self.work / ".codex"
        directory.mkdir()
        target = self.work / "session"
        target.write_text("{}")
        path = directory / "auth.json"
        with mock.patch.object(Path, "home", return_value=self.work):
            path.symlink_to(target)
            with self.assertRaises(OSError):
                codex_response.headers()
            path.unlink()
            path.write_text("{}")
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                codex_response.headers()

    def test_codex_sends_only_one_message_and_no_tools(self):
        message = dict(type="message", role="assistant", status="completed",
                       content=[dict(type="output_text", text="{}")])
        response = dict(model="m", reasoning=dict(effort="high"), status="completed",
                        tools=[], tool_choice="none", store=False, output=[message])
        with mock.patch.object(codex_response, "headers", return_value={}), \
                mock.patch.object(codex_response.http.client, "HTTPSConnection") as https:
            conn = https.return_value
            result = conn.getresponse.return_value
            result.status = 200
            result.__iter__.return_value = [b"data: " + json.dumps(
                dict(type="response.completed", response=response)).encode()]
            self.assertEqual(codex_response.complete("m", "high", "extrait", {}), "{}")
            https.assert_called_once_with("chatgpt.com")
            body = json.loads(conn.request.call_args.args[2])
            self.assertEqual(body["input"], [dict(role="user", content="extrait")])
            self.assertEqual((body["tools"], body["tool_choice"], body["store"]), ([], "none", False))
            for status in (302, 401):
                result.status = status
                with self.assertRaises(ValueError):
                    codex_response.complete("m", "high", "extrait", {})
            self.assertEqual(conn.request.call_count, 3)
        for override in (dict(model="autre"), dict(tools=["web"]), dict(status="incomplete"),
                         dict(tool_choice="auto"), dict(output=[message, dict(type="function_call")])):
            with self.assertRaises(ValueError):
                codex_response.validated({**response, **override}, "m", "high")


class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(routing, "which", side_effect=lambda name: name))

    def test_parallel_research_preserves_order_and_retries_wrong_schema(self):
        barrier = threading.Barrier(2, timeout=5)

        def first(*args, timeout):
            barrier.wait()
            return 'réponse : {"topics": [1]}'

        def second(*args, timeout):
            if second_runner.call_count == 1:
                barrier.wait()
                return '{"items":[]}'
            return '```json\n{"topics": [2]}\n```'

        second_runner = mock.Mock(side_effect=second)
        runners = {"claude": mock.Mock(side_effect=first), "codex": second_runner}
        levels = mock.Mock(return_value={})
        clients = wt.transports.Clients(wt.SCHEMAS, runners, levels)
        budget = wt.Budget()
        schema = wt.SCHEMAS / "impact.schema.json"
        results = wt.research.research_all("p", schema, self.work, "impact", ["codex", "claude"],
                                           clients=clients, log=mock.Mock(), budget=budget)
        self.assertEqual(list(results.items()), [("codex", {"topics": [2]}), ("claude", {"topics": [1]})])
        self.assertEqual((self.work / "impact.prompt.md").read_text(), "p")
        self.assertEqual(levels.call_args_list, [mock.call(budget)] * 3)
        for provider, count in (("codex", 2), ("claude", 1)):
            self.assertEqual(runners[provider].call_args_list,
                             [mock.call("p", self.work, "impact", schema, True, timeout=3600)] * count)

    def test_resume_keeps_previous_result_if_other_provider_turns_red(self):
        previous = {"claude": {"items": []}}
        levels = mock.Mock(side_effect=[{}, {"codex": "red"}])
        failed = mock.Mock(side_effect=subprocess.TimeoutExpired("recherche", 120))
        clients = wt.transports.Clients(wt.SCHEMAS, {"codex": failed}, levels)
        results = wt.research.research_all("p", wt.SCHEMAS / "research.schema.json", self.work, "gap1",
                                           ["codex", "claude"], previous, clients=clients,
                                           log=mock.Mock(), budget=wt.Budget())
        self.assertEqual(results, previous)
        self.assertEqual(levels.call_count, 2)
        failed.assert_called_once()


class RoleTests(test_pipeline.PipelineCase):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(wt, "log"))

    def test_crossed_cli_and_method(self):
        for writer, verifier in (("claude", "codex"), ("codex", "claude")):
            runners = {name: mock.Mock(wraps=fake_runner(name)) for name in wt.PROVIDERS}
            with mock.patch.dict(wt.RUNNERS, runners), mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                self.assertEqual(wt.main(["weekly", "--date", "2026-11-23", "--no-push",
                                          "--researchers", writer, "--writer", writer, "--cross-check"]), 0)
                text = (self.root / out.getvalue().strip().split(" : ")[-1]).read_text()
            self.assertIn(f"Rédaction : {writer} ({wt.MODEL_NAMES[writer]})", text)
            self.assertIn(f"extraits datés ({verifier}, {wt.MODEL_NAMES[verifier]})", text)
            self.assertEqual([(c.args[2], c.args[4]) for c in runners[writer].call_args_list],
                             [("research.trends", True), ("research", True), ("synthesis", False)])
            self.assertEqual([(c.args[2], c.args[4]) for c in runners[verifier].call_args_list],
                             [("verification-1", False)])

    def test_defaults_and_exclusions(self):
        self.assertEqual(routing.choose(list(wt.PROVIDERS))[1], ("claude", "claude"))
        self.assertEqual(routing.choose(["codex"])[1], ("codex", "codex"))
        cases: tuple[dict, ...] = (
            dict(allowed=[]), dict(allowed=["codex", "typo"]), dict(allowed=["codex", "codex"]),
            dict(allowed=["claude"], researchers=["codex"]), dict(allowed=["codex"], writer="claude"),
            dict(allowed=["claude"], cross_check=True),
            dict(allowed=list(wt.PROVIDERS), verifier="claude", cross_check=True))
        for options in cases:
            with self.assertRaises(wt.PipelineError):
                routing.choose(**options)

    def test_unavailable_or_red_never_replaces_requested_role(self):
        levels = {"codex": "red", "claude": "amber"}
        usable, missing = routing.pick_providers(list(wt.PROVIDERS), routing.Roles(), levels)
        self.assertEqual(usable, ["claude"])
        self.assertIn("red", missing[0])
        for roles in (routing.Roles("codex", "claude"), routing.Roles("claude", "codex")):
            with self.assertRaisesRegex(wt.PipelineError, "red"):
                routing.pick_providers(["claude"], roles, levels)
        with mock.patch.object(routing, "which", return_value=None), self.assertRaisesRegex(wt.PipelineError, "absente"):
            routing.pick_providers(["codex"], routing.Roles(), {})

    def test_incomplete_cross_check_blocks_the_edition(self):
        verifier = mock.Mock(return_value='{"decisions":[]}')
        with mock.patch.dict(wt.RUNNERS, {"codex": verifier}), \
                mock.patch("sys.stderr"), mock.patch("sys.stdout"):
            self.assertEqual(wt.main(["due", "--today", "2026-11-23", "--no-push",
                                      "--researchers", "claude", "--verifier", "codex"]), 1)
            verifier.assert_called_once()
            self.assertFalse(list(wt.RUNS.glob("*/weekly/*.md")))
