"""Tests for the orchestrator. No test starts an agent."""

import datetime as dt
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import advise

FINDING = {
    "claim": "C1",
    "finding": "Too broad | by far.",
    "evidence": "sources/x.txt",
    "consequence": "Breaks.",
    "settled_by": "A test.",
}


class ReplyTest(unittest.TestCase):
    def test_claude(self):
        output = {
            "type": "result",
            "subtype": "success",
            "result": "ok",
            "num_turns": 3,
            "total_cost_usd": 0.5,
            "permission_denials": [{}],
        }
        reply = advise.parse_claude(json.dumps(output))
        self.assertEqual((reply.text, reply.denials, reply.cost), ("ok", 1, 0.5))

    def test_claude_failure_keeps_the_cost(self):
        output = {
            "subtype": "error_max_budget_usd",
            "is_error": True,
            "total_cost_usd": 5,
        }
        with self.assertRaises(advise.AgentFailure) as caught:
            advise.parse_claude(json.dumps(output))
        self.assertEqual(caught.exception.reply.cost, 5)

    def test_claude_api_error_is_explained(self):
        output = {"subtype": "success", "is_error": True, "result": "Not logged in"}
        with self.assertRaisesRegex(advise.AgentFailure, "Not logged in"):
            advise.parse_claude(json.dumps(output))

    def test_copilot(self):
        events = [
            {"type": "assistant.message", "data": {"content": "first"}},
            {"type": "session.usage_checkpoint", "data": {"totalNanoAiu": 2e9}},
            {"type": "assistant.message", "data": {"content": "last"}},
            {"type": "session.usage_checkpoint", "data": {"totalNanoAiu": 3e9}},
        ]
        reply = advise.parse_copilot("\n".join(map(json.dumps, events)) + "\nnoise")
        self.assertEqual((reply.text, reply.cost), ("last", 3))

    def test_json_is_found_in_prose(self):
        text = 'Given {this}, see:\n```json\n{"findings": []}\n```'
        self.assertEqual(advise.extract_json(text, "findings"), {"findings": []})
        with self.assertRaises(advise.AdviseError):
            advise.extract_json("nothing", "findings")


class CommandTest(unittest.TestCase):
    def test_reviewers_have_no_shell_web_or_write_tool(self):
        for interface in ("claude", "copilot"):
            reviewer = advise.Participant("reviewer", interface, "m")
            command = " ".join(advise.reviewer_command(reviewer, "prompt")).lower()
            for tool in ("bash", "shell", "web", "edit", "write", "allow-all"):
                with self.subTest(interface=interface, tool=tool):
                    self.assertNotIn(tool, command)

    def test_author_has_no_shell_and_writes_named_files_only(self):
        author = advise.Participant("author", "claude", "m")
        command = advise.author_command(author, Path("/t"), ("draft.md",), None, 1.0)
        self.assertNotIn("Bash", " ".join(command))
        self.assertEqual(
            [item for item in command if item.startswith("Edit(")],
            ["Edit(//t/draft.md)"],
        )


class ValidationTest(unittest.TestCase):
    def test_findings_get_identifiers(self):
        findings = advise.validate_findings({"findings": [FINDING, FINDING]}, "b")
        self.assertEqual([item["id"] for item in findings], ["B1", "B2"])

    def test_finding_without_evidence(self):
        with self.assertRaises(advise.AdviseError):
            advise.validate_findings({"findings": [FINDING | {"evidence": " "}]}, "a")

    def test_too_many_findings(self):
        with self.assertRaises(advise.AdviseError):
            advise.validate_findings({"findings": [FINDING] * 6}, "a")

    def test_every_finding_is_answered_and_refusals_have_evidence(self):
        accept = {"id": "A1", "action": "accept", "reason": "Fixed."}
        advise.validate_responses({"responses": [accept]}, {"A1"})
        for bad in ([], [accept, accept], [accept | {"action": "refute"}]):
            with self.subTest(bad=bad), self.assertRaises(advise.AdviseError):
                advise.validate_responses({"responses": bad}, {"A1"})

    def test_upheld_finding_needs_evidence(self):
        item = {"id": "A1", "verdict": "uphold", "reason": "Still.", "evidence": ""}
        with self.assertRaises(advise.AdviseError):
            advise.validate_rebuttals({"rebuttals": [item]}, {"A1"})

    def test_arguments(self):
        parser = advise.build_parser()
        for bad in (
            ["new", "../x"],
            ["run", "t", "--second-reviewer", "copilot:auto"],
            ["run", "t", "--second-reviewer", "other:m"],
            ["run", "t", "--max-usd", "nan"],
        ):
            with self.subTest(bad=bad), mock.patch("sys.stderr"):
                with self.assertRaises(SystemExit):
                    parser.parse_args(bad)


class TopicTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.topic = self.root / "advice" / "t"
        self.topic.mkdir(parents=True)
        claim = {
            "id": "C1",
            "text": "x",
            "confidence": "Unsourced",
            "load_bearing": True,
        }
        checks = {"C1": {"evidence": "unsourced", "command": {"status": "none"}}}
        advise.write_json(self.topic / "claims.json", {"claims": [claim]})
        advise.write_json(self.topic / "checks.json", {"results": checks})
        (self.topic / "draft.md").write_text("# Advice\n\nDo it [C1].\n")
        (self.topic / "CRITERIA.md").write_text("criteria\n")
        (self.topic / "sources").mkdir()
        self.review("a", [FINDING])
        self.review("b", [])

    def review(self, slot, findings):
        data = {"findings": advise.validate_findings({"findings": findings}, slot)}
        advise.write_json(self.topic / f"review-{slot}.json", data)

    def respond(self, action):
        item = {"id": "A1", "action": action, "reason": "Because.", "evidence": "C1"}
        advise.write_json(self.topic / "response.json", {"responses": [item]})

    def test_draft_and_claims_must_agree(self):
        advise.validate_draft(self.topic)
        for text in ("Do it [C1, C2].", "Do it."):
            (self.topic / "draft.md").write_text(text)
            with self.subTest(text=text), self.assertRaises(advise.AdviseError):
                advise.validate_draft(self.topic)

    def test_packet_holds_no_review(self):
        with tempfile.TemporaryDirectory() as packet:
            advise.make_packet(self.topic, Path(packet))
            names = {path.name for path in Path(packet).iterdir()}
        self.assertEqual(names, set(advise.PACKET))

    def test_accepted_finding_is_not_dissent(self):
        self.respond("accept")
        text = advise.render(self.topic)
        self.assertIn("No reviewer upheld", text)
        self.assertIn("1 findings, 1 accepted", text)

    def test_upheld_finding_shows_both_sides(self):
        self.respond("refute")
        with self.assertRaises(advise.AdviseError):
            advise.render(self.topic)
        item = {"id": "A1", "verdict": "uphold", "reason": "No.", "evidence": "line 3"}
        advise.write_json(self.topic / "rebuttal-a.json", {"rebuttals": [item]})
        text = advise.render(self.topic)
        for part in ("Too broad \\| by far.", "Because.", "line 3", "1 upheld"):
            self.assertIn(part, text)

    def test_unfilled_criteria_stop_the_draft(self):
        (self.topic / "CRITERIA.md").write_text("REPLACE: The question")
        args = advise.build_parser().parse_args(
            ["run", "t", "--second-reviewer", "copilot:m"]
        )
        with mock.patch.object(advise, "ADVICE_DIR", self.root / "advice"):
            with self.assertRaisesRegex(advise.AdviseError, "REPLACE"):
                advise.Run(args).draft()

    def test_review_refuses_claims_changed_after_the_check(self):
        checks = json.loads((self.topic / "checks.json").read_text())
        advise.write_json(self.topic / "checks.json", checks | {"claims_sha256": "old"})
        args = advise.build_parser().parse_args(
            ["run", "t", "--second-reviewer", "copilot:m"]
        )
        with mock.patch.object(advise, "ADVICE_DIR", self.root / "advice"):
            with self.assertRaisesRegex(advise.AdviseError, "run the check again"):
                advise.Run(args).review()

    def test_decisions_and_rechecks(self):
        (self.topic / "ADVICE.md").write_text("x")
        self.respond("accept")
        decisions = self.root / "advice" / "DECISIONS.tsv"
        parse = advise.build_parser().parse_args
        with (
            mock.patch.object(advise, "ADVICE_DIR", self.root / "advice"),
            mock.patch.object(advise, "DECISIONS", decisions),
        ):
            common = ["--recheck", "2027-01-01", "--no-commit"]
            with self.assertRaisesRegex(advise.AdviseError, "--url"):
                advise.decide(parse(["decide", "t", "applied", *common]))
            url = ["--url", "https://example.com/1"]
            advise.decide(parse(["decide", "t", "applied", *url, *common]))
            self.assertNotIn("due", advise.report(dt.date(2026, 12, 31)))
            text = advise.report(dt.date(2027, 1, 1))
        self.assertIn("1 decisions, 1 applied. 1 of 1", text)
        self.assertIn("advise.py check t", text)

    def test_cost_total(self):
        state = self.root / "state.tsv"
        for cost, unit in ((1.5, "usd"), (50, "ai-credit"), (None, "usd")):
            advise.append_row(state, advise.STATE_FIELDS, {"cost": cost, "unit": unit})
        text = advise.cost_summary(state)
        self.assertIn("about 2.00 USD", text)
        self.assertIn("1 sessions reported no cost", text)


class CommitTest(unittest.TestCase):
    def test_other_staged_work_is_left_alone(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)

            def git(*args):
                done = subprocess.run(
                    ["git", "-C", temporary, *args],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                return done.stdout.split()

            git("init", "-q")
            git("config", "user.name", "t")
            git("config", "user.email", "t@example.com")
            (root / "topic").mkdir()
            (root / "topic" / "draft.md").write_text("x")
            (root / "other.txt").write_text("y")
            git("add", "other.txt")
            advise.commit(root, root / "topic", "Record draft")
            self.assertEqual(
                git("ls-tree", "-r", "--name-only", "HEAD"), ["topic/draft.md"]
            )
            self.assertEqual(git("diff", "--cached", "--name-only"), ["other.txt"])


if __name__ == "__main__":
    unittest.main()
