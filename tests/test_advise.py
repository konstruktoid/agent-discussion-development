"""Tests for the orchestrator. No test starts an agent."""

import datetime as dt
import inspect
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar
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
            command = " ".join(advise.reviewer_command(reviewer, "prompt", 2.5)).lower()
            for tool in ("bash", "shell", "web", "edit", "write", "allow-all"):
                with self.subTest(interface=interface, tool=tool):
                    self.assertNotIn(tool, command)

    def test_claude_reviewers_get_the_spending_limit(self):
        claude = advise.reviewer_command(advise.Participant("r", "claude", "m"), "p", 2.5)
        self.assertEqual(claude[claude.index("--max-budget-usd") + 1], "2.5")
        copilot = advise.reviewer_command(advise.Participant("r", "copilot", "m"), "p", 2.5)
        self.assertNotIn("--max-budget-usd", copilot)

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
            with self.subTest(bad=bad), mock.patch("sys.stderr"), self.assertRaises(SystemExit):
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
        advise.write_json(self.topic / "problems.json", {"problems": []})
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

    def test_command_with_missing_program_is_refused(self):
        claim = {"id": "C1", "text": "x", "confidence": "Certain", "load_bearing": True,
                 "check": {"argv": ["rg", "x"], "expect": ""}}  # fmt: skip
        advise.write_json(self.topic / "claims.json", {"claims": [claim]})
        with (
            mock.patch.object(advise.cc.shutil, "which", return_value=None),
            mock.patch.object(advise.cc, "sandbox_available", return_value=True),
            self.assertRaisesRegex(advise.AdviseError, "C1 runs rg, which is not installed"),
        ):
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
        with (
            mock.patch.object(advise, "ADVICE_DIR", self.root / "advice"),
            self.assertRaisesRegex(advise.AdviseError, "REPLACE"),
        ):
            advise.Run(args).draft()

    def test_review_refuses_claims_changed_after_the_check(self):
        checks = json.loads((self.topic / "checks.json").read_text())
        advise.write_json(self.topic / "checks.json", checks | {"claims_sha256": "old"})
        args = advise.build_parser().parse_args(
            ["run", "t", "--second-reviewer", "copilot:m"]
        )
        with (
            mock.patch.object(advise, "ADVICE_DIR", self.root / "advice"),
            self.assertRaisesRegex(advise.AdviseError, "run the check again"),
        ):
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


class ProgressTest(TopicTest):
    def run_for(self):
        args = advise.build_parser().parse_args(
            ["run", "t", "--second-reviewer", "copilot:m", "--no-commit"]
        )
        with mock.patch.object(advise, "ADVICE_DIR", self.root / "advice"):
            return advise.Run(args)

    def test_a_file_without_a_record_is_not_complete(self):
        flow = self.run_for()
        self.assertEqual(flow.pending()[0], "draft")
        flow.mark("draft")
        flow.mark("check")
        self.assertEqual(flow.pending()[0], "review")

    def test_a_missing_output_reruns_its_phase_and_later_ones(self):
        self.respond("accept")
        (self.topic / "ADVICE.md").write_text("x")
        flow = self.run_for()
        for phase in flow.PHASES:
            flow.mark(phase)
        self.assertEqual(flow.pending(), [])
        (self.topic / "review-a.json").unlink()
        self.assertEqual(flow.pending(), ["review", "revise", "recheck", "rebut", "finish"])

    def test_marking_an_earlier_phase_forgets_later_ones(self):
        flow = self.run_for()
        for phase in ("draft", "check", "review"):
            flow.mark(phase)
        flow.mark("draft")
        self.assertEqual(flow.completed(), ["draft"])

    def test_a_stopped_run_reruns_with_fresh_later_outputs(self):
        flow = self.run_for()
        flow.mark("draft")
        calls = []
        for phase in flow.PHASES[1:]:
            setattr(flow, phase, lambda phase=phase: calls.append(
                (phase, sorted(path.name for path in flow.dir.glob("review-*.json")))
            ))  # fmt: skip
        flow.all()
        self.assertEqual(calls[0], ("check", ["review-a.json", "review-b.json"]))
        self.assertEqual(calls[1], ("review", []))

    def test_a_failed_redo_does_not_look_complete(self):
        self.respond("accept")
        (self.topic / "ADVICE.md").write_text("x")
        flow = self.run_for()
        for phase in flow.PHASES:
            flow.mark(phase)
        (self.topic / "response.json").unlink()

        def fail():
            raise advise.AdviseError("session failed")

        flow.revise = fail
        with self.assertRaises(advise.AdviseError):
            flow.all()
        self.assertEqual(flow.completed(), ["draft", "check", "review"])
        self.respond("accept")
        self.assertEqual(flow.pending()[0], "revise")

    def test_a_redone_review_starts_clean_after_the_revision_used_it(self):
        self.respond("accept")
        flow = self.run_for()
        for phase in ("draft", "check", "review", "revise"):
            flow.mark(phase)
        (self.topic / "review-a.json").unlink()
        seen = []

        def review():
            seen.append(sorted(path.name for path in self.topic.glob("review-*.json")))
            raise advise.AdviseError("stop")

        flow.review = review
        with self.assertRaises(advise.AdviseError):
            flow.all()
        self.assertEqual(seen, [[]])

    def test_a_write_that_is_stopped_keeps_the_last_record(self):
        flow = self.run_for()
        flow.mark("draft")
        before = sorted(path.name for path in self.topic.iterdir())
        write = Path.write_text

        def stopped(path, text, **options):
            write(path, text[:10], **options)
            raise KeyboardInterrupt

        with mock.patch.object(Path, "write_text", stopped), self.assertRaises(KeyboardInterrupt):
            flow.mark("check")
        self.assertEqual(flow.completed(), ["draft"])
        self.assertEqual(sorted(path.name for path in self.topic.iterdir()), before)

    def test_a_redo_stopped_between_phases_still_clears_the_old_later_outputs(self):
        self.respond("accept")
        flow = self.run_for()
        for phase in flow.PHASES:
            flow.mark(phase)
        (self.topic / "review-a.json").unlink()
        flow.review = lambda: [self.review(slot, []) for slot in "ab"]
        with mock.patch.object(flow, "commit", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            flow.all()
        self.assertEqual(flow.completed(), ["draft", "check", "review"])
        self.assertTrue((self.topic / "response.json").is_file())
        seen = []

        def revise():
            seen.append((self.topic / "response.json").is_file())
            self.respond("accept")
            raise advise.AdviseError("stop")

        # The second attempt keeps what the first one wrote: only files from before the redo are cleared.
        for _ in range(2):
            later = self.run_for()
            later.revise = revise
            with self.assertRaises(advise.AdviseError):
                later.all()
        self.assertEqual(seen, [False, True])

    def finished_clone(self, claim, result):
        """A finished run whose sources directory is missing, and the later phases that run again."""
        self.respond("accept")
        (self.topic / "ADVICE.md").write_text("x")
        advise.write_json(self.topic / "claims.json", {"claims": [claim]})
        digest = advise.cc.digest(self.topic / "claims.json")
        advise.write_json(self.topic / "checks.json", {"claims_sha256": digest, "results": {"C1": result}})
        flow = self.run_for()
        for phase in flow.PHASES:
            flow.mark(phase)
        flow.save_progress(context=None)
        (self.topic / "sources").rmdir()
        calls = []
        for phase in flow.PHASES:
            setattr(flow, phase, lambda phase=phase: calls.append(phase))
        return flow, calls

    def files(self):
        return {str(path): path.read_bytes() for path in self.topic.rglob("*") if path.is_file()}

    def test_a_clone_reruns_only_the_check_unless_a_command_result_differs(self):
        claim = {"id": "C1", "text": "x", "confidence": "Likely", "load_bearing": True,
                 "check": {"argv": ["true"], "expect": ""}}  # fmt: skip
        passed = {"status": "passed", "approval": "person", "exit_code": 0}
        flow, calls = self.finished_clone(claim, {"evidence": "unsourced", "command": passed})
        before = self.files()
        with mock.patch.object(advise.cc, "run_check") as run, mock.patch("builtins.print"):
            for stop in (KeyboardInterrupt, {"status": "not-run"}, {"status": "failed", "output": "timed out"}):
                run.side_effect = [dict(stop) if isinstance(stop, dict) else stop]
                with self.subTest(stop=stop), self.assertRaises((KeyboardInterrupt, advise.AdviseError)):
                    flow.all()
                self.assertEqual(self.files(), before)
                self.assertFalse((self.topic / "sources").exists())
            run.side_effect = [passed | {"approval": "sandbox"}]
            flow.all()
            self.assertEqual((calls, self.files()), ([], before))
            # The restored directory is enough: the next run does not check again.
            flow.all()
            (self.topic / "sources").rmdir()
            run.side_effect = [passed | {"status": "failed", "exit_code": 1}]
            flow.all()
        self.assertEqual(calls, ["rebut", "finish"])
        checks = json.loads((self.topic / "checks.json").read_text())
        self.assertEqual(checks["results"]["C1"]["command"]["status"], "failed")
        self.assertEqual(
            json.loads((self.topic / "problems.json").read_text())["problems"], ["C1 (load-bearing): command failed"]
        )

    def test_a_clone_fetches_a_missing_saved_source_and_keeps_the_later_phases(self):
        source = {"type": "url", "location": "https://example.com", "date": "undated", "quote": "q" * 20}
        claim = {"id": "C1", "text": "x", "confidence": "Likely", "load_bearing": True, "source": source}
        with mock.patch.object(advise.cc, "fetch_url", return_value="q" * 20) as fetch, mock.patch("builtins.print"):
            advise.write_json(self.topic / "claims.json", {"claims": [claim]})
            result = advise.cc.check_claims(self.topic, None, None)["results"]["C1"]
            saved = self.topic / result["saved_as"]
            saved.unlink()
            flow, calls = self.finished_clone(claim, result)
            before = self.files()
            fetch.side_effect = advise.cc.SourceError("offline")
            with self.assertRaisesRegex(advise.AdviseError, "t: C1 .source unreadable.*Nothing was changed"):
                flow.all()
            self.assertEqual(self.files(), before)
            fetch.side_effect = None
            flow.all()
        self.assertEqual(calls, [])
        self.assertEqual(saved.read_text(), "q" * 20)

    def test_a_restore_stopped_at_any_write_is_completed_by_the_next_run(self):
        source = {"type": "url", "location": "https://example.com", "date": "undated", "quote": "q" * 20}
        claim = {"id": "C1", "text": "x", "confidence": "Likely", "load_bearing": True, "source": source}
        claim["check"] = {"argv": ["true"], "expect": ""}
        passed = {"status": "passed", "approval": "sandbox", "exit_code": 0}
        old = {"evidence": "quote-found", "saved_as": "sources/a.txt", "command": passed}
        copy, write, replace = advise.shutil.copyfile, Path.write_text, Path.replace
        steps = [0, 0]

        def step(target):
            """Count the writes in the topic, and say whether this one is where the run stops."""
            steps[0] += str(target).startswith(str(self.topic))
            return steps[0] == steps[1] and str(target).startswith(str(self.topic))

        def torn_copy(start, target, **options):
            if step(target):
                write(Path(target), Path(start).read_text()[:5])
                raise KeyboardInterrupt
            return copy(start, target, **options)

        def torn_write(path, text, **options):
            if step(path):
                write(path, text[:5], **options)
                raise KeyboardInterrupt
            return write(path, text, **options)

        def stopped_replace(path, target):
            if step(target):
                raise KeyboardInterrupt
            return replace(path, target)

        stopped = True
        with (
            mock.patch.object(advise.cc, "fetch_url", return_value="The page says something else now."),
            mock.patch.object(advise.cc, "run_check", side_effect=lambda *_: passed | {"output": "new"}),
            mock.patch("builtins.print"),
        ):
            while stopped:
                for name in ("problems.json", "progress.json"):
                    (self.topic / name).unlink(missing_ok=True)
                advise.write_json(self.topic / "problems.json", {"problems": []})
                (self.topic / "sources").mkdir(exist_ok=True)
                for path in (self.topic / "sources").iterdir():
                    path.unlink()
                self.review("a", [FINDING])
                flow, calls = self.finished_clone(claim, old)
                steps[:] = [0, steps[1] + 1]
                with (
                    self.subTest(step=steps[1]),
                    mock.patch.object(advise.shutil, "copyfile", torn_copy),
                    mock.patch.object(Path, "write_text", torn_write),
                    mock.patch.object(Path, "replace", stopped_replace),
                ):
                    try:
                        flow.all()
                        stopped = False
                    except KeyboardInterrupt:
                        steps[1], at = -1, steps[1]
                        flow.all()
                        steps[1] = at
                checks = json.loads((self.topic / "checks.json").read_text())
                self.assertEqual(checks["results"]["C1"]["evidence"], "quote-missing")
                saved = self.topic / checks["results"]["C1"]["saved_as"]
                self.assertEqual(saved.read_text(), "The page says something else now.")
                self.assertEqual(json.loads((self.topic / "command-output.json").read_text()), {"C1": "new"})
                self.assertEqual(
                    json.loads((self.topic / "problems.json").read_text())["problems"],
                    ["C1 (load-bearing): quote-missing"],
                )
                # A stop while a phase is recorded repeats that phase.
                self.assertEqual((set(calls), calls[-1]), ({"rebut", "finish"}, "finish"))
                self.assertEqual([path.name for path in self.topic.glob(".*")], [])
        self.assertGreater(steps[1], 5)

    def test_a_restore_stopped_halfway_never_pairs_new_results_with_old_pages(self):
        source = {"type": "url", "location": "https://example.com", "date": "undated", "quote": "q" * 20}
        claim = {"id": "C1", "text": "x", "confidence": "Likely", "load_bearing": True, "source": source}
        other = claim | {"id": "C2", "source": source | {"location": "https://example.org"}}
        advise.write_json(self.topic / "claims.json", {"claims": [claim, other]})
        with mock.patch.object(advise.cc, "fetch_url", return_value="q" * 20 + " old"):
            results = advise.cc.check_claims(self.topic, None, None)["results"]
        flow = self.run_for()
        for phase in flow.PHASES:
            flow.mark(phase)
            setattr(flow, phase, lambda: None)
        flow.save_progress(context=None)
        self.respond("accept")
        (self.topic / "ADVICE.md").write_text("x")
        # The missing page belongs to a claim that is gone, so the files that are left satisfy the new results.
        (self.topic / results["C2"]["saved_as"]).unlink()
        advise.write_json(self.topic / "claims.json", {"claims": [claim]})
        with mock.patch.object(advise.cc, "fetch_url", return_value="q" * 20 + " new"), mock.patch("builtins.print"):
            with (
                mock.patch.object(advise.shutil, "copytree", side_effect=KeyboardInterrupt),
                self.assertRaises(KeyboardInterrupt),
            ):
                flow.all()
            flow.all()
        self.assertEqual((self.topic / results["C1"]["saved_as"]).read_text(), "q" * 20 + " new")
        self.assertEqual([path.name for path in self.topic.glob(".*")], [])

    def test_a_restore_removes_command_output_that_the_new_check_did_not_produce(self):
        claim = {"id": "C1", "text": "x", "confidence": "Likely", "load_bearing": True,
                 "check": {"argv": ["true"], "expect": ""}}  # fmt: skip
        passed = {"status": "passed", "approval": "sandbox", "exit_code": 0}
        flow, calls = self.finished_clone(claim, {"evidence": "unsourced", "command": passed})
        (self.topic / "command-output.json").write_text('{"C1": "old"}')
        with mock.patch.object(advise.cc, "run_check", return_value=dict(passed)), mock.patch("builtins.print"):
            flow.all()
        self.assertEqual(calls, [])
        self.assertFalse((self.topic / "command-output.json").exists())

    def test_restored_evidence_restarts_a_review_that_only_one_reviewer_finished(self):
        claim = {"id": "C1", "text": "x", "confidence": "Unsourced", "load_bearing": True}
        flow, calls = self.finished_clone(claim, {"evidence": "unsourced", "command": {"status": "none"}})
        flow.mark("check")
        (self.topic / "review-b.json").unlink()
        flow.review = lambda: calls.append(sorted(path.name for path in self.topic.glob("review-*.json")))
        with (
            mock.patch.object(flow, "clear", side_effect=KeyboardInterrupt),
            mock.patch("builtins.print"),
            self.assertRaises(KeyboardInterrupt),
        ):
            flow.all()
        # The evidence is restored now, so only the record says that the first review has to go.
        self.assertTrue((self.topic / "sources").is_dir())
        with mock.patch("builtins.print"):
            flow.all()
        self.assertEqual(calls[0], [])

    def test_a_stopped_revision_is_not_checked_before_it_is_accepted(self):
        claim = {"id": "C1", "text": "x", "confidence": "Unsourced", "load_bearing": True}
        flow, calls = self.finished_clone(claim, {"evidence": "unsourced", "command": {"status": "none"}})
        flow.mark("review")
        advise.write_json(self.topic / "problems.json", {"problems": ["original"]})
        added = claim | {"id": "C2", "check": {"argv": ["uncited"], "expect": ""}}
        seen = []

        def revise():
            seen.append(json.loads((self.topic / "problems.json").read_text())["problems"])
            raise advise.AdviseError("stop")

        flow.revise = revise
        # The revision may have changed only the draft, which no digest in checks.json covers.
        (self.topic / "draft.md").write_text("half-edited [C1]")
        with mock.patch.object(advise.cc, "check_claims", side_effect=AssertionError):
            for claims in ([claim], [claim, added]):
                advise.write_json(self.topic / "claims.json", {"claims": claims})
                with self.subTest(claims=len(claims)), self.assertRaisesRegex(advise.AdviseError, "stop"):
                    flow.all()
        self.assertEqual((seen, calls), ([["original"], ["original"]], []))

    def test_a_clone_stopped_before_the_recheck_leaves_the_check_to_it(self):
        claim = {"id": "C1", "text": "x", "confidence": "Unsourced", "load_bearing": True}
        flow, calls = self.finished_clone(claim, {"evidence": "unsourced", "command": {"status": "none"}})
        flow.mark("revise")
        with mock.patch.object(advise.cc, "check_claims", side_effect=AssertionError):
            flow.all()
        self.assertEqual(calls, ["recheck", "rebut", "finish"])

    def test_a_recheck_uses_the_recorded_context_or_stops(self):
        context = self.root / "context"
        context.mkdir()
        claim = {"id": "C1", "text": "x", "confidence": "Likely", "load_bearing": True}
        claim["source"] = {"type": "file", "location": "a.txt", "date": "undated", "quote": "q" * 20}
        advise.write_json(self.topic / "claims.json", {"claims": [claim]})
        flow = self.run_for()
        with mock.patch.object(advise, "ROOT", self.root), mock.patch("builtins.print"):
            with self.assertRaisesRegex(advise.AdviseError, "pass --context"):
                flow.recall_context()
            flow.context = context
            flow.remember_context()
            self.assertEqual(flow.progress()["context"], "context")
            later = self.run_for()
            later.recall_context()
        self.assertEqual(later.context, context.resolve())

    def test_a_resumed_run_uses_the_recorded_context_before_any_phase(self):
        context = self.root / "context"
        context.mkdir()
        with mock.patch.object(advise, "ROOT", self.root), mock.patch("builtins.print"):
            first = self.run_for()
            first.context = context
            first.remember_context()
            later = self.run_for()
            with (
                mock.patch.object(later, "remember_context", side_effect=RuntimeError("stop")),
                self.assertRaisesRegex(RuntimeError, "stop"),
            ):
                later.all()
        self.assertEqual(later.context, context.resolve())

    def test_a_run_without_a_context_rechecks_commands_in_scratch_but_not_file_sources(self):
        claim = {"id": "C1", "text": "x", "confidence": "Likely", "load_bearing": True}
        claim["check"] = {"argv": ["echo", "hi"], "expect": "hi"}
        advise.write_json(self.topic / "claims.json", {"claims": [claim]})
        with mock.patch.object(advise, "ROOT", self.root), mock.patch("builtins.print"):
            flow = self.run_for()
            flow.remember_context()
            self.assertIn("context", flow.progress())
            self.assertIsNone(flow.progress()["context"])
            later = self.run_for()
            later.recall_context()
            self.assertIsNone(later.context)
            # A later run with a context is not forgotten by one without.
            (self.root / "context").mkdir()
            flow.context = self.root / "context"
            flow.remember_context()
            flow.context = None
            flow.remember_context()
            self.assertEqual(flow.progress()["context"], "context")
            flow.save_progress(context=None)
            claim["source"] = {"type": "file", "location": "a.txt", "date": "undated", "quote": "q" * 20}
            advise.write_json(self.topic / "claims.json", {"claims": [claim]})
            with self.assertRaisesRegex(advise.AdviseError, "pass --context"):
                self.run_for().recall_context()

    def test_a_retried_revision_reads_the_saved_warnings(self):
        advise.write_json(self.topic / "problems.json", {"problems": ["C1 (load-bearing): unsourced"]})
        claims = json.loads((self.topic / "claims.json").read_text())
        claims["claims"].append(dict(claims["claims"][0], id="C2", load_bearing=False))
        advise.write_json(self.topic / "claims.json", claims)
        flow = self.run_for()
        tasks = []

        def author(phase, files, task):
            tasks.append(task)
            self.respond("accept")

        flow._author = author
        flow.revise()
        self.assertIn("A1", tasks[0])

    def test_an_unchecked_claim_is_reported_not_raised(self):
        claim = {"id": "C9", "text": "x", "confidence": "Unsourced", "load_bearing": True}
        self.assertEqual(
            advise.cc.problems([claim], {"results": {}}), ["C9 (load-bearing): not checked, added after the check"]
        )

    def test_check_brings_a_finished_advisory_up_to_date(self):
        self.respond("accept")
        (self.topic / "ADVICE.md").write_text("stale")
        flow = self.run_for()
        for phase in flow.PHASES:
            flow.mark(phase)
        checks = json.loads((self.topic / "checks.json").read_text())
        with (
            mock.patch.object(advise.cc, "check_claims", return_value=checks),
            mock.patch("builtins.print"),
        ):
            flow.check_again()
        self.assertIn("## Evidence Check", (self.topic / "ADVICE.md").read_text())


def prediction(number):
    return {
        "question": f"Will thing {number} happen?",
        "date": "2099-01-01",
        "resolution_source": "https://example.com",
        "comparison_class": "Comparable releases.",
    }


FRAME = {
    "premise": "",
    "sub_questions": ["a", "b", "c"],
    "predictions": [prediction(n) for n in range(5)],
}
IDS = [f"F{n}" for n in range(1, 6)]


class AskCommandTest(unittest.TestCase):
    def test_slug(self):
        cases = {
            "What is the future of Linux security?": "what-is-the-future-of-linux-security",
            "Säkerhet i Linux": "sakerhet-i-linux",
        }
        for question, slug in cases.items():
            self.assertEqual(advise.question_slug(question), slug)
        self.assertLessEqual(len(advise.question_slug("word " * 40)), 64)
        self.assertRegex(advise.question_slug("x" * 99), advise.TOPIC_PATTERN)
        with self.assertRaises(advise.AdviseError):
            advise.question_slug("???")

    def test_panel_size_and_duplicates(self):
        parser = advise.build_parser()
        claude, gpt = ["--with", "claude:opus"], ["--with", "copilot:gpt-6"]
        for panel in (claude, claude + claude, claude + ["--with", "claude:OPUS"],
                      claude + gpt + ["--with", "copilot:a", "--with", "copilot:b", "--with", "copilot:c"]):
            args = parser.parse_args(["ask", "q", *panel])
            with self.subTest(panel=panel), mock.patch("sys.stderr"), self.assertRaises(SystemExit):
                advise.check_panel(parser, args)
        with mock.patch("sys.stderr"):
            advise.check_panel(parser, parser.parse_args(["ask", "q", *claude, *gpt]))
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            parser.parse_args(["ask", "q", *claude, "--with", "copilot:auto"])

    def test_context_must_not_overlap_this_question(self):
        parser = advise.build_parser()
        with tempfile.TemporaryDirectory() as temporary:
            advice = Path(temporary) / "advice"
            for name in ("q", "q/p1", "other"):
                (advice / name).mkdir(parents=True)
            panel = ["--with", "claude:opus", "--with", "copilot:gpt-6"]
            with mock.patch.object(advise, "ADVICE_DIR", advice), mock.patch("sys.stderr"):
                for context, refused in ((temporary, True), (advice / "q", True), (advice / "q/p1", True),
                                         (advice / "other", False)):  # fmt: skip
                    args = parser.parse_args(["ask", "q", *panel, "--context", str(context)])
                    with self.subTest(context=context):
                        if refused:
                            with self.assertRaises(SystemExit):
                                advise.check_panel(parser, args)
                        else:
                            advise.check_panel(parser, args)

    def test_panel_warnings(self):
        warnings = advise.panel_warnings(["claude:opus", "copilot:claude-sonnet-5.5"])
        self.assertTrue(any("three are recommended" in item for item in warnings))
        self.assertTrue(any("same family (anthropic)" in item for item in warnings))
        self.assertEqual(
            advise.panel_warnings(["claude:opus", "copilot:gpt-6", "copilot:gemini-3"]), []
        )

    def test_research_has_web_and_no_shell_or_write(self):
        for interface in ("claude", "copilot"):
            member = advise.Participant("p1", interface, "m")
            command = advise.panel_command(member, "prompt", True, Path("/c"), 1.0)
            text = " ".join(command).lower()
            with self.subTest(interface=interface):
                self.assertIn("web", text)
                for tool in ("bash", "edit", "write", "allow-all-tools", "allow-all-paths"):
                    self.assertNotIn(tool, text)
                self.assertEqual(command[-2:], ["--add-dir", "/c"])
        copilot = advise.panel_command(advise.Participant("p", "copilot", "m"), "p", True, None, 1)
        self.assertIn("--deny-tool=shell", copilot)
        self.assertIn(advise.COPILOT_UNUSED_SERVER, copilot)
        self.assertNotIn("--disable-builtin-mcps", copilot)

    def test_disprove_pass_has_no_web(self):
        for interface in ("claude", "copilot"):
            member = advise.Participant("p1", interface, "m")
            text = " ".join(advise.panel_command(member, "prompt", False, None, 1.0)).lower()
            with self.subTest(interface=interface):
                for tool in ("web", "bash", "edit", "write", "allow-all"):
                    self.assertNotIn(tool, text)


class FrameTest(unittest.TestCase):
    def test_valid_frame_is_numbered(self):
        frame = advise.validate_frame(FRAME, True, dt.date(2026, 1, 1))
        self.assertEqual([item["id"] for item in frame["predictions"]], IDS)

    def test_bad_frames(self):
        today = dt.date(2026, 1, 1)
        bad = (
            FRAME | {"sub_questions": ["a", "b"]},
            FRAME | {"predictions": FRAME["predictions"][:4]},
            FRAME | {"predictions": [prediction(0) | {"date": "2025-01-01"}] * 5},
            FRAME | {"predictions": [prediction(0) | {"comparison_class": " "}] * 5},
            FRAME | {"predictions": [prediction(0) | {"resolution_source": ""}] * 5},
        )
        for frame in bad:
            with self.subTest(frame=frame), self.assertRaises(advise.AdviseError):
                advise.validate_frame(frame, True, today)
        with self.assertRaises(advise.AdviseError):
            advise.validate_frame(FRAME, False, today)
        advise.validate_frame(FRAME | {"predictions": []}, False, today)

    def test_probabilities(self):
        good = {"probabilities": dict.fromkeys(IDS, 0.5)}
        self.assertEqual(advise.validate_probabilities(good, IDS, "p1")["F1"], 0.5)
        self.assertEqual(advise.validate_probabilities({}, [], "p1"), {})
        for bad in (
            {"probabilities": dict.fromkeys(IDS[:4], 0.5)},
            {"probabilities": dict.fromkeys(IDS, 1.5)},
            {"probabilities": dict.fromkeys(IDS, False)},
        ):
            with self.subTest(bad=bad), self.assertRaises(advise.AdviseError):
                advise.validate_probabilities(bad, IDS, "p1")

    def test_references(self):
        advise.validate_references("x [P1:C1, P2:C2]", {"P1": {"C1"}, "P2": {"C2"}}, "p1")
        with self.assertRaises(advise.AdviseError):
            advise.validate_references("x [P1:C9]", {"P1": {"C1"}}, "p1")

    def test_frame_needs_a_person(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "frame.json"
            advise.write_json(path, FRAME)
            with mock.patch("sys.stdin") as stdin, mock.patch("builtins.print"):
                stdin.isatty.return_value = False
                with self.assertRaisesRegex(advise.AdviseError, "terminal"):
                    advise.accept_frame(path, True)


def make_ask(directory, panel=("claude:opus", "copilot:gpt-6", "copilot:gemini-3")):
    args = advise.build_parser().parse_args(
        ["ask", "q?", *[item for spec in panel for item in ("--with", spec)], "--no-commit"]
    )
    settings = {"question": "q?", "output": "both", "panel": list(panel)}
    return advise.Ask(Path(directory), settings, args)


class RepairTest(unittest.TestCase):
    def test_raw_line_breaks_in_a_string_are_accepted(self):
        text = '{"position": "## Answers\n\nFirst line.\nSecond line."}'
        self.assertIn("Second line.", advise.extract_json(text, "position")["position"])

    def test_one_repair_without_the_web_then_stop(self):
        with tempfile.TemporaryDirectory() as temporary:
            ask = make_ask(temporary)
            for replies, succeeds in ((["nothing", '{"k": 1}'], True), (["nothing", "still nothing"], False)):
                with (
                    self.subTest(succeeds=succeeds),
                    mock.patch.object(ask, "_session", autospec=True, side_effect=replies) as session,
                ):
                    with mock.patch("builtins.print"):
                        if succeeds:
                            self.assertEqual(ask._reply(ask.panel[0], "x", "t", {}, True, "k", dict), {"k": 1})
                        else:
                            with self.assertRaises(advise.AdviseError):
                                ask._reply(ask.panel[0], "x", "t", {}, True, "k", dict)
                    signature = inspect.signature(advise.Ask._session)
                    sent = [signature.bind(ask, *call.args, **call.kwargs).arguments for call in session.call_args_list]
                    self.assertEqual(
                        [(call["phase"], call["web"], sorted(call["files"])) for call in sent],
                        [("x", True, []), ("x-repair", False, ["previous-reply.txt"])],
                    )


class PositionTest(unittest.TestCase):
    def test_a_position_needs_a_load_bearing_claim(self):
        claim = {"id": "C1", "text": "x", "confidence": "Unsourced", "load_bearing": False}
        data = {"position": "Text [C1].", "claims": [claim], "probabilities": {}}
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "p1"
            with self.assertRaisesRegex(advise.AdviseError, "load-bearing"):
                advise.Ask._accept_position(data, folder, [])
            claim["load_bearing"] = True
            self.assertEqual(
                advise.Ask._accept_position(data, folder, []),
                {"probabilities": {}, "base_rates": {}, "resolved": {}, "settings": [], "interactions": []},
            )

    def test_a_refused_position_writes_nothing_and_an_accepted_one_replaces_the_old(self):
        claim = {"id": "C1", "text": "x", "confidence": "Unsourced", "load_bearing": True}
        data = {"position": "New [C1].", "claims": [claim], "probabilities": {}}
        old = {"position.md": "old", "claims.json": "old", "initial.json": "old"}
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "p1"
            folder.mkdir()
            for name, text in old.items():
                (folder / name).write_text(text)
            with mock.patch.object(advise, "validate_base_rates", side_effect=advise.AdviseError("bad rate")), \
                    self.assertRaisesRegex(advise.AdviseError, "bad rate"):  # fmt: skip
                advise.Ask._accept_position(data, folder, [])
            self.assertEqual({path.name: path.read_text() for path in folder.iterdir()}, old)
            advise.Ask._accept_position(data, folder, [])
            self.assertEqual((folder / "position.md").read_text(), "New [C1].\n")
            self.assertFalse((folder / "initial.json").exists())

    def test_a_load_bearing_claim_may_be_cited_in_a_field_instead_of_the_position(self):
        claims = [
            {"id": name, "text": "x", "confidence": "Unsourced", "load_bearing": True} for name in ("C1", "C2")
        ]
        data = {"position": "Text [C1].", "claims": claims, "probabilities": {}}
        setting = {"name": "k", "coverage": {"CIS": {"status": "required", "claim": "C2"}}}
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "p1"
            for fields in (
                {"settings": [{"name": "k", "held": "no", "held_claim": "C2"}]},
                {"settings": [{"name": "k", "interaction_claim": "C2"}]},
                {"settings": [setting]},
                {"interactions": [{"mechanism": "m", "claim": "C2"}]},
                {"base_rates": {"F1": {"events": 1, "of": 5, "claim": "C2"}}},
                {"resolved": {"F1": {"answer": "yes", "claim": "C2"}}},
            ):
                with (
                    self.subTest(fields=fields),
                    mock.patch.object(advise, "validate_base_rates", return_value={}),
                    mock.patch.object(advise, "validate_resolved", return_value={}),
                ):
                    advise.Ask._accept_position(data | fields, folder, [])
            for bad in (
                data, data | {"settings": [{"name": "C2"}]}, data | {"settings": "C2"}, data | {"unresolved": "C2"},
                data | {"position": "Text.", "settings": [setting, {"held_claim": "C1"}]},
            ):  # fmt: skip
                with self.subTest(bad=bad), self.assertRaisesRegex(advise.AdviseError, "does not cite load-bearing"):
                    advise.Ask._accept_position(bad, folder, [])

    def test_a_deeply_nested_field_does_not_exhaust_the_stack(self):
        nested = {"claim": "C1"}
        for _ in range(5000):
            nested = [nested]
        self.assertEqual(advise.field_citations(nested), {"C1"})

    CLAIMS: ClassVar = {
        "C1": {"id": "C1", "source": {"type": "url", "location": "https://example.com"}},
        "C2": {"id": "C2", "confidence": "Unsourced"},
    }

    def test_each_model_cites_a_sourced_claim_for_its_own_base_rate(self):
        good = {"base_rates": {"F1": {"events": 1, "of": 5, "claim": "C1"}}}
        found = advise.validate_base_rates(good, ["F1"], self.CLAIMS, "p1")["F1"]
        self.assertEqual((found["events"], found["of"], found["rate"]), (1, 5, 0.2))
        for bad in (
            {"base_rates": {}},
            {"base_rates": {"F1": {"events": 1, "of": 5, "claim": "C9"}}},
            {"base_rates": {"F1": {"events": 1, "of": 5, "claim": "C2"}}},
            {"base_rates": {"F1": {"rate": 0.2, "claim": "C1"}}},
            {"base_rates": {"F1": {"events": 6, "of": 5, "claim": "C1"}}},
            {"base_rates": {"F1": {"events": 0, "of": 0, "claim": "C1"}}},
            {"base_rates": {"F1": {"events": 0.5, "of": 5, "claim": "C1"}}},
            {"base_rates": {"F1": {"events": True, "of": 5, "claim": "C1"}}},
            {"base_rates": {"F1": 0.2}},
            {"base_rates": {"F1": {"events": 1, "of": 5, "claim": ["C1"]}}},
        ):
            with self.subTest(bad=bad), self.assertRaises(advise.AdviseError):
                advise.validate_base_rates(bad, ["F1"], self.CLAIMS, "p1")

    def test_none_found_needs_a_reason_and_no_claim_or_rate(self):
        reason = "Searched CISA and NVD; no count of comparable releases exists."
        good = {"base_rates": {"F1": {"none_found": reason}, "F2": {"events": 1, "of": 5, "claim": "C1"}}}
        found = advise.validate_base_rates(good, ["F1", "F2"], self.CLAIMS, "p1")
        self.assertEqual(found["F1"], {"none_found": reason})
        self.assertEqual((found["F2"]["events"], found["F2"]["of"], found["F2"]["claim"]), (1, 5, "C1"))
        for bad in (
            {"none_found": ""},
            {"none_found": "  "},
            {"none_found": ["none"]},
            {"none_found": reason, "claim": "C1"},
            {"none_found": reason, "rate": 0.5},
        ):
            with self.subTest(bad=bad), self.assertRaises(advise.AdviseError):
                advise.validate_base_rates({"base_rates": {"F1": bad}}, ["F1"], self.CLAIMS, "p1")

    def test_a_settled_prediction_has_no_median_unless_its_claim_was_conceded(self):
        panel = [advise.Participant("p1", "claude", "opus"), advise.Participant("p2", "copilot", "gpt-6")]
        prediction = {
            "id": "F1", "question": "Q?", "date": "2099-01-01", "resolution_source": "s", "comparison_class": "c",
        }  # fmt: skip
        base = {"events": 1, "of": 5, "claim": "C1"}
        initial = {
            "p1": {
                "base_rates": {"F1": base}, "probabilities": {"F1": 0.1},
                "resolved": {"F1": {"answer": "yes", "claim": "C2"}},
            },
            "p2": {"base_rates": {"F1": base}, "probabilities": {"F1": 0.9}, "resolved": {}},
        }  # fmt: skip
        final = {m.name: {"probabilities": initial[m.name]["probabilities"], "replies": []} for m in panel}
        def table(status):
            return "\n".join(advise.render_predictions([prediction], panel, ["a", "b"], initial, final, status))

        self.assertIn("| no median | settled: yes per P1:C2 | no median |", table({}))
        self.assertNotIn("withdrawn", table({}))
        text = table({"P1:C2": {"status": "withdrawn"}})
        self.assertIn("| P1: 1 of 5 (P1:C1); P2: 1 of 5 (P2:C1) | P1 0.10, P2 0.90 | P1 0.10, P2 0.90 |", text)
        self.assertIn("- **F1:** yes per P1:C2, which its model conceded.", text)
        self.assertIn("settled: yes per P1:C2", table({"P1:C2": {"status": "contested"}}))
        self.assertIn("settled: yes per P1:C2", table({"P1:C2": {"status": "open"}}))

    def test_base_rates_are_counts_and_a_weak_claim_is_flagged(self):
        panel = [advise.Participant("p1", "claude", "opus"), advise.Participant("p2", "copilot", "gpt-6"),
                 advise.Participant("p3", "copilot", "gemini-3")]  # fmt: skip
        prediction = {
            "id": "F1", "question": "Q?", "date": "2099-01-01", "resolution_source": "s", "comparison_class": "c",
        }  # fmt: skip
        initial = {
            m.name: {"base_rates": {"F1": {"events": n, "of": 5, "claim": claim}}, "probabilities": {"F1": 0.5}}
            for m, n, claim in zip(panel, (0, 2, 3), ("C1", "C2", "C3"))
        }
        final = {m.name: {"probabilities": {"F1": 0.5}, "replies": []} for m in panel}
        status = {"P1:C1": {"status": "withdrawn"}, "P2:C2": {"status": "open"}, "P3:C3": {"status": "contested"}}
        text = "\n".join(advise.render_predictions([prediction], panel, ["a", "b", "c"], initial, final, status))
        self.assertIn(
            "| P1: 0 of 5 (P1:C1, withdrawn); P2: 2 of 5 (P2:C2, open); P3: 3 of 5 (P3:C3, contested) | "
            "0.50 (0.50 to 0.50) |", text
        )
        self.assertIn("base 0 of 5 (P1:C1, withdrawn), 0.50 to 0.50", text)
        self.assertNotIn("0.00", text)

    def test_two_models_show_both_numbers_and_none_found_says_what_follows(self):
        panel = [advise.Participant("p1", "claude", "opus"), advise.Participant("p2", "copilot", "gpt-6")]
        prediction = {
            "id": "F1", "question": "Q?", "date": "2099-01-01", "resolution_source": "s", "comparison_class": "c",
        }  # fmt: skip
        initial = {
            "p1": {"base_rates": {"F1": {"events": 0, "of": 5, "claim": "C1"}}, "probabilities": {"F1": 0.1}},
            "p2": {"base_rates": {"F1": {"none_found": "Nothing fits."}}, "probabilities": {"F1": 0.4}},
        }
        final = {
            "p1": {"probabilities": {"F1": 0.1}, "replies": []},
            "p2": {"probabilities": {"F1": 0.3}, "replies": [], "base_rate_replies": {"F1": {"adopt": "P1:C1"}}},
        }
        text = "\n".join(advise.render_predictions([prediction], panel, ["a", "b"], initial, final))
        self.assertIn("| P1: 0 of 5 (P1:C1); P2: none found, adopts P1:C1 |", text)
        self.assertIn("| P1 0.10, P2 0.40 | P1 0.10, P2 0.30 |", text)
        final["p2"]["base_rate_replies"] = {"F1": {"not_adopted": "Different class."}}
        text = "\n".join(advise.render_predictions([prediction], panel, ["a", "b"], initial, final))
        self.assertIn("P2: none found, does not adopt another's: Different class.", text)

    def test_a_model_without_a_base_rate_must_adopt_another_or_say_why_not(self):
        owed = {"F1": {"P1:C1"}}
        self.assertEqual(
            advise.validate_base_rate_replies({"base_rate_replies": {"F1": {"adopt": "P1:C1"}}}, owed, "p2"),
            {"F1": {"adopt": "P1:C1"}},
        )
        self.assertEqual(
            advise.validate_base_rate_replies(
                {"base_rate_replies": {"F1": {"not_adopted": " Other class. "}}}, owed, "p2"
            ),
            {"F1": {"not_adopted": "Other class."}},
        )
        self.assertEqual(advise.validate_base_rate_replies({}, {}, "p2"), {})
        for bad in (
            {},
            {"base_rate_replies": {}},
            {"base_rate_replies": {"F1": {"adopt": "P1:C9"}}},
            {"base_rate_replies": {"F1": {"not_adopted": " "}}},
            {"base_rate_replies": {"F1": {"adopt": "P1:C1", "not_adopted": "x"}}},
            {"base_rate_replies": {"F1": {"adopt": "P1:C1"}, "F2": {"adopt": "P1:C1"}}},
        ):
            with self.subTest(bad=bad), self.assertRaises(advise.AdviseError):
                advise.validate_base_rate_replies(bad, owed, "p2")
        with self.assertRaises(advise.AdviseError):
            advise.validate_base_rate_replies({"base_rate_replies": {"F1": {"adopt": "P1:C1"}}}, {}, "p2")
        for adopt in (["P1:C1"], {"id": "P1:C1"}):
            with self.subTest(adopt=adopt), self.assertRaises(advise.AdviseError):
                advise.validate_base_rate_replies({"base_rate_replies": {"F1": {"adopt": adopt}}}, owed, "p2")

    def test_a_settled_prediction_names_its_answer_and_a_sourced_claim(self):
        good = {"resolved": {"F1": {"answer": "yes", "claim": "C1"}}}
        self.assertEqual(
            advise.validate_resolved(good, ["F1", "F2"], self.CLAIMS, "p1"), {"F1": {"answer": "yes", "claim": "C1"}}
        )
        self.assertEqual(advise.validate_resolved({}, ["F1"], self.CLAIMS, "p1"), {})
        for bad in (
            {"resolved": {"F9": {"answer": "yes", "claim": "C1"}}},
            {"resolved": {"F1": {"answer": "maybe", "claim": "C1"}}},
            {"resolved": {"F1": {"answer": "no", "claim": "C2"}}},
            {"resolved": ["F1"]},
            {"resolved": {"F1": {"answer": "yes", "claim": {"id": "C1"}}}},
        ):
            with self.subTest(bad=bad), self.assertRaises(advise.AdviseError):
                advise.validate_resolved(bad, ["F1"], self.CLAIMS, "p1")


class ResumeTest(unittest.TestCase):
    def test_a_member_with_a_missing_position_file_is_asked_again(self):
        with tempfile.TemporaryDirectory() as temporary:
            ask = make_ask(temporary)
            advise.write_json(Path(temporary) / "frame.json", FRAME)
            for member in ask.panel:
                folder = Path(temporary) / member.name
                folder.mkdir()
                for name in ask.MEMBER_FILES["independent"]:
                    (folder / name).write_text("{}")
            (Path(temporary) / "p2" / "claims.json").unlink()
            asked = []
            with mock.patch.object(ask, "_reply", lambda member, *rest: asked.append(member.name) or {}):
                ask.independent()
            self.assertEqual(asked, ["p2"])

    def test_disproof_refuses_claims_changed_after_the_check(self):
        with tempfile.TemporaryDirectory() as temporary:
            ask = make_ask(temporary)
            advise.write_json(Path(temporary) / "frame.json", FRAME)
            claim = {"id": "C1", "text": "x", "confidence": "Unsourced", "load_bearing": True}
            for member in ask.panel:
                folder = Path(temporary) / member.name
                folder.mkdir()
                advise.write_json(folder / "claims.json", {"claims": [claim]})
                digest = advise.cc.digest(folder / "claims.json")
                advise.write_json(folder / "checks.json", {"claims_sha256": digest, "results": {}})
            advise.write_json(Path(temporary) / "p3" / "claims.json", {"claims": [claim | {"text": "y"}]})
            with self.assertRaisesRegex(advise.AdviseError, "p3/claims.json changed"):
                ask._positions()


    def test_restored_evidence_restarts_only_the_unfinished_phase(self):
        for phase, output in (("disprove", "disproof.json"), ("reply", "final.json")):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as temporary:
                ask, root = make_ask(temporary), Path(temporary)
                advise.write_json(root / "frame.json", FRAME)
                claim = {"id": "C1", "text": "x", "confidence": "Unsourced", "load_bearing": True}
                for member in ask.panel:
                    (root / member.name).mkdir()
                    advise.write_json(root / member.name / "claims.json", {"claims": [claim]})
                    for name in ("position.md", "initial.json", "disproof.json"):
                        (root / member.name / name).write_text("{}")
                    advise.cc.check_claims(root / member.name, None, None)
                (root / "p1" / output).write_text("{}")
                (root / "p2" / "sources").rmdir()
                done = list(ask.PHASES[: ask.PHASES.index(phase)])
                ask.save_progress(completed=done, context=None)
                seen = []

                def stop(seen=seen, root=root):
                    seen.append(sorted(str(path.relative_to(root)) for path in root.glob("p*/*.json")))
                    raise advise.AdviseError("stop")

                setattr(ask, phase, stop)
                with mock.patch("builtins.print"), self.assertRaisesRegex(advise.AdviseError, "stop"):
                    ask.all()
                self.assertFalse([name for name in seen[0] if name.endswith(output)])
                self.assertEqual(ask.completed(), done)
                self.assertEqual("p1/disproof.json" in seen[0], phase == "reply")


class SummaryTest(unittest.TestCase):
    def test_summarize_refuses_a_question_that_stopped_before_its_replies(self):
        with tempfile.TemporaryDirectory() as temporary:
            ask = make_ask(temporary)
            advise.write_json(Path(temporary) / "frame.json", FRAME)
            ask.mark("frame")
            with self.assertRaisesRegex(advise.AdviseError, "stopped at its independent phase"):
                ask.resummarize()

    def test_a_json_summary_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            ask = make_ask(temporary)
            for member in ask.panel:
                (Path(temporary) / member.name).mkdir()
                advise.write_json(Path(temporary) / member.name / "final.json", {"replies": []})
                advise.write_json(Path(temporary) / member.name / "disproof.json", {"challenges": []})
            advise.write_json(Path(temporary) / "frame.json", FRAME)
            with (
                mock.patch.object(ask, "_session", return_value='<summary>{"summary": "x"}</summary>'),
                mock.patch("builtins.print"),
                self.assertRaisesRegex(advise.AdviseError, "must be Markdown"),
            ):
                ask.summary()
            self.assertFalse((Path(temporary) / "summary.md").exists())

    def test_the_summary_gets_the_benchmark_coverage_and_the_claim_statuses(self):
        with tempfile.TemporaryDirectory() as temporary:
            ask = make_ask(temporary)
            settings = [{"name": "s", "coverage": {"DISA": {"status": "required", "claim": "C1", "version": "V1R3"}}}]
            for member in ask.panel:
                (Path(temporary) / member.name).mkdir()
                advise.write_json(Path(temporary) / member.name / "final.json", {"replies": []})
                advise.write_json(Path(temporary) / member.name / "disproof.json", {"challenges": []})
                advise.write_json(Path(temporary) / member.name / "initial.json", {"settings": settings})
            advise.write_json(Path(temporary) / "frame.json", FRAME | {"benchmarks": ["DISA"]})
            sent = {}
            with mock.patch.object(
                ask, "_session", side_effect=lambda *a, **k: sent.update(a[3]) or "<summary>Summary.</summary>"
            ):
                ask.summary()
            self.assertEqual(sent["settings-coverage.json"]["settings"][0]["coverage"]["DISA"][0]["status"], "required")
            self.assertEqual(sent["claim-status.json"], {})


class SummaryInteractionsTest(unittest.TestCase):
    def test_the_summary_gets_the_re_stated_interactions(self):
        with tempfile.TemporaryDirectory() as temporary:
            ask = make_ask(temporary)
            old = {"mechanism": "m", "settings": ["a", "b"], "precedence": "old", "effect": "cancels", "claim": "C1"}
            new = {"mechanism": "m", "settings": ["a", "b"], "precedence": "new", "effect": "weakens"}
            for member in ask.panel:
                folder = Path(temporary) / member.name
                folder.mkdir()
                reply = {"claim": f"{ask.label(member)}:C1", "verdict": "correct", "reason": "r", "corrected": "c",
                         "interactions": [new]}  # fmt: skip
                advise.write_json(folder / "final.json", {"replies": [reply]})
                advise.write_json(folder / "disproof.json", {"challenges": []})
                advise.write_json(folder / "initial.json", {"interactions": [old]})
            advise.write_json(Path(temporary) / "frame.json", FRAME)
            sent = {}
            with mock.patch.object(
                ask, "_session", side_effect=lambda *a, **k: sent.update(a[3]) or "<summary>Summary.</summary>"
            ):
                ask.summary()
            first = sent["interactions.json"][ask.label(ask.panel[0])][0]
            self.assertEqual((first["precedence"], first["claim"], first["restated"]), ("new", "C1", True))


class SummaryTextTest(unittest.TestCase):
    def test_only_the_tagged_block_is_the_summary(self):
        reply = "I have read the files and am writing the summary now.\n<summary>\nTwo settings.\n</summary>\nDone."
        self.assertEqual(advise.extract_summary(reply), "Two settings.")
        for bad in (
            "No tags here.",
            "<summary>a</summary><summary>b</summary>",
            "<summary>  </summary>",
            '<summary>{"summary": "x"}</summary>',
            "<summary>```json\n{}```</summary>",
        ):
            with self.subTest(bad=bad), self.assertRaises(advise.AdviseError):
                advise.extract_summary(bad)

    def test_a_skipped_forecast_has_no_forecast_section_in_the_summary(self):
        reply = "<summary>\n## Where the Evidence Points\n\nA.\n\n## Forecast\n\nB.\n</summary>"
        self.assertIn("## Forecast", advise.extract_summary(reply))
        with self.assertRaises(advise.AdviseError):
            advise.extract_summary(reply, forecast_skipped=True)
        plain = "<summary>Forecasting is hard.</summary>"
        self.assertEqual(advise.extract_summary(plain, forecast_skipped=True), "Forecasting is hard.")

    def test_a_summary_without_tags_is_asked_for_once_more(self):
        with tempfile.TemporaryDirectory() as temporary:
            ask = make_ask(temporary)
            for member in ask.panel:
                (Path(temporary) / member.name).mkdir()
                advise.write_json(Path(temporary) / member.name / "final.json", {"replies": []})
                advise.write_json(Path(temporary) / member.name / "disproof.json", {"challenges": []})
            advise.write_json(Path(temporary) / "frame.json", FRAME)
            replies = iter(["Plain text, no tags.", "Narration.\n<summary>The answer.</summary>"])
            asked = []

            def session(member, phase, task, files, web):
                asked.append((phase, web, "previous-reply.txt" in files))
                return next(replies)

            with mock.patch.object(ask, "_session", side_effect=session), mock.patch("builtins.print"):
                ask.summary()
            self.assertEqual(asked, [("summary", False, False), ("summary-repair", False, True)])
            self.assertEqual((Path(temporary) / "summary.md").read_text(), "The answer.\n")
            reason = Path(temporary) / ".logs" / f"summary-repair-{ask.panel[1].name}.reason"
            self.assertIn("exactly one <summary>", reason.read_text())


class DeferralTest(unittest.TestCase):
    SUBS: ClassVar = ["a?", "b?", "c?"]

    def test_a_prediction_about_what_is_newly_required_needs_the_edition_checked(self):
        base = {"question": "Will DISA publish a revision that newly requires init_on_alloc=1?", "date": "2099-01-01",
                "resolution_source": "s", "comparison_class": "c"}  # fmt: skip
        for bad in (base, base | {"baseline": " "}, base | {"baseline": ["x"]}):
            with self.subTest(bad=bad), self.assertRaises(advise.AdviseError):
                advise.validate_predictions([bad] * 5)
        checked = base | {"baseline": "RHEL 10 STIG V1R3, 2026-09-17: no rule for init_on_alloc"}
        found = advise.validate_predictions([checked] * 5)
        self.assertEqual(found[0]["baseline"], "RHEL 10 STIG V1R3, 2026-09-17: no rule for init_on_alloc")
        plain = base | {"question": "Will DISA publish a RHEL 10 STIG revision in 2027?"}
        self.assertNotIn("baseline", advise.validate_predictions([plain] * 5)[0])
        text = "\n".join(advise.format_predictions(found))
        self.assertIn("baseline: RHEL 10 STIG V1R3", text)
        shown = "\n".join(advise.render_predictions(
            found[:1], [advise.Participant("p1", "claude", "opus")], ["a"],
            {"p1": {"base_rates": {"F1": {"none_found": "x"}}, "probabilities": {"F1": 0.1}}},
            {"p1": {"probabilities": {"F1": 0.1}}},
        ))
        self.assertIn("Baseline: RHEL 10 STIG V1R3", shown)

    def test_a_model_with_no_base_rate_is_owed_the_counts_the_others_found(self):
        with tempfile.TemporaryDirectory() as temporary:
            ask = make_ask(temporary, ("claude:opus", "copilot:gpt-6"))
            counted = {"F1": {"events": 0, "of": 5, "claim": "C3"}, "F2": {"none_found": "x"}}
            nothing = {"F1": {"none_found": "x"}, "F2": {"none_found": "y"}}
            for member, rates in zip(ask.panel, (counted, nothing)):
                (Path(temporary) / member.name).mkdir()
                advise.write_json(Path(temporary) / member.name / "initial.json", {"base_rates": rates})
            self.assertEqual(ask.base_rates_owed(ask.panel[1]), {"F1": {"P1:C3"}})
            self.assertEqual(ask.base_rates_owed(ask.panel[0]), {})

    def test_a_frame_defers_its_predictions_with_a_reason_or_gives_them(self):
        deferred = {"sub_questions": self.SUBS, "predictions_deferred": " candidates unknown "}
        frame = advise.validate_frame(deferred, True)
        self.assertEqual((frame["predictions"], frame["predictions_deferred"]), ([], "candidates unknown"))
        for bad in (
            deferred | {"predictions": [prediction(n) for n in range(5)]},
            deferred | {"predictions_deferred": ["x"]},
        ):
            with self.subTest(bad=bad), self.assertRaises(advise.AdviseError):
                advise.validate_frame(bad, True)
        with self.assertRaises(advise.AdviseError):
            advise.validate_frame(deferred, False)
        with self.assertRaises(advise.AdviseError):
            advise.validate_frame({"sub_questions": self.SUBS}, True)

    def test_predictions_written_later_are_checked_like_the_frames(self):
        raw = [prediction(n) for n in range(5)]
        self.assertEqual([item["id"] for item in advise.validate_predictions(raw)], ["F1", "F2", "F3", "F4", "F5"])
        with self.assertRaises(advise.AdviseError):
            advise.validate_predictions(raw[:2])
        with self.assertRaises(advise.AdviseError):
            advise.validate_predictions([*raw[:4], prediction(4) | {"date": "2001-01-01"}], dt.date(2026, 12, 19))
        with tempfile.TemporaryDirectory() as temporary, mock.patch("sys.stdin") as stdin, mock.patch("builtins.print"):
            path = Path(temporary) / "predictions.json"
            advise.write_json(path, {"predictions": raw})
            stdin.isatty.return_value = False
            with self.assertRaisesRegex(advise.AdviseError, "predictions needs a person"):
                advise.accept_predictions(path)

    def test_an_estimate_that_fails_validation_writes_nothing(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "p1"
            folder.mkdir()
            old = {"id": "C1", "text": "x", "confidence": "Unsourced", "load_bearing": True}
            advise.write_json(folder / "claims.json", {"claims": [old]})
            advise.write_json(folder / "initial.json", {"probabilities": {}})
            rate = {
                "id": "C2", "text": "Rain fell on 3 of 10 days.", "confidence": "Likely", "load_bearing": False,
                "source": {"type": "url", "location": "https://example.com", "date": "undated",
                           "quote": "Rain fell on 3 of 10 days"},
            }  # fmt: skip
            counted = {"F1": {"events": 3, "of": 10, "claim": "C2"}}
            good = {"claims": [rate], "probabilities": {"F1": 0.2}, "base_rates": counted}
            for bad in (
                good | {"base_rates": {"F1": {"events": 3, "of": 10, "claim": "C1"}}},
                good | {"claims": [old]},
                good | {"claims": "C2"},
                good | {"probabilities": {}},
            ):
                with self.subTest(bad=bad), self.assertRaises((advise.AdviseError, advise.cc.ClaimError)):
                    advise.Ask._accept_estimate(bad, folder, ["F1"])
                self.assertEqual(len(advise.cc.load_claims(folder / "claims.json")), 1)
                self.assertFalse((folder / "estimate.json").exists())
            advise.Ask._accept_estimate(good, folder, ["F1"])
            self.assertEqual(len(advise.cc.load_claims(folder / "claims.json")), 2)
            self.assertEqual(advise.read_json(folder / "initial.json")["probabilities"], {"F1": 0.2})
            self.assertTrue((folder / "estimate.json").is_file())


class SettingsTest(unittest.TestCase):
    BENCHMARKS: ClassVar = ["CIS", "DISA STIG"]
    CLAIMS: ClassVar = {
        "C1": {"id": "C1", "load_bearing": True, "source": {"type": "url"}},
        "C2": {"id": "C2", "load_bearing": True, "check": {"argv": ["true"]}},
        "C3": {"id": "C3", "load_bearing": False, "source": {"type": "url"}},
        "C4": {"id": "C4", "load_bearing": True, "confidence": "Unsourced"},
    }

    def setting(self, item=None, **changes):
        cis = {"status": "not_required", "claim": "C1", "version": "RHEL 10 v1.0.1", "evidence": "mapping"}
        disa = {"status": "required", "claim": "C2", "version": "RHEL 10 STIG V1R3", "evidence": "publisher"}
        whole = {
            "name": "init_on_free", "value": "1", "coverage": {"CIS": cis, "DISA STIG": disa} | changes,
            "interaction_claim": "C1",
            "distribution_default": {"status": "on", "detail": "Ubuntu 26.04", "claim": "C1"},
        }  # fmt: skip
        return {"settings": [whole | (item or {})]}

    def test_every_benchmark_needs_a_status_a_load_bearing_sourced_claim_and_an_edition(self):
        found = advise.validate_settings(self.setting(), self.BENCHMARKS, self.CLAIMS, "p1")
        self.assertEqual(found[0]["coverage"]["DISA STIG"]["claim"], "C2")
        unknown = self.setting(CIS={"status": "unknown"})
        self.assertEqual(advise.validate_settings(unknown, self.BENCHMARKS, self.CLAIMS, "p1")[0]["coverage"]["CIS"],
                         {"status": "unknown"})  # fmt: skip
        for bad in (
            {"settings": [{"name": "x", "value": "1",
                           "coverage": {"CIS": {"status": "required", "claim": "C1", "version": "v"}}}]},
            self.setting(CIS={"status": "maybe", "claim": "C1", "version": "v"}),
            self.setting(CIS={"status": "required", "claim": "C3", "version": "v"}),
            self.setting(CIS={"status": "required", "claim": "C4", "version": "v"}),
            self.setting(CIS={"status": "required", "claim": "C9", "version": "v"}),
            self.setting(CIS={"status": "required", "claim": "C1"}),
            self.setting(CIS={"status": "required", "claim": "C1", "version": "v"}),
            self.setting(CIS={"status": "required", "claim": "C1", "version": "v", "evidence": "blog"}),
            {"settings": "none"},
            {},
        ):
            with self.subTest(bad=bad), self.assertRaises(advise.AdviseError):
                advise.validate_settings(bad, self.BENCHMARKS, self.CLAIMS, "p1")
        self.assertEqual(advise.validate_settings({}, [], self.CLAIMS, "p1"), [])
        self.assertEqual(advise.validate_settings({"settings": []}, self.BENCHMARKS, self.CLAIMS, "p1"), [])

    def test_a_question_about_cancelling_settings_needs_each_pair_checked(self):
        question = "Which settings that the role enables make a host weaker, or cancel each other?"
        self.assertTrue(advise.INTERACTIVE.search(question))
        self.assertFalse(advise.INTERACTIVE.search("Which settings does CIS require?"))
        self.assertTrue(advise.INTERACTIVE.search("Which settings that the collection already enables matter?"))
        pair = {
            "mechanism": "kernel boot arguments for page initialisation",
            "settings": ["page_poison=1", "init_on_alloc"],
            "precedence": "page_poison=1 wins: init_on_alloc is turned off", "effect": "overrides", "claim": "C1",
        }  # fmt: skip
        found = advise.validate_interactions({"interactions": [pair]}, self.CLAIMS, "p1", True)
        self.assertEqual(found, [pair])
        self.assertEqual(advise.validate_interactions({}, self.CLAIMS, "p1", False), [])
        for bad in (
            None,
            [],
            [{**pair, "settings": ["page_poison=1"]}],
            [{**pair, "settings": ["page_poison=1", " page_poison=1 "]}],
            [{**pair, "effect": "maybe"}],
            [{**pair, "claim": "C3"}],
            [{**pair, "claim": "C9"}],
            [{**pair, "precedence": ""}],
            [{**pair, "settings": ["slub_debug=P", "slub_debug"]}],
            [{**pair, "settings": ["Page_Poison=1", "page_poison = 0"]}],
            [{k: v for k, v in pair.items() if k != "mechanism"}],
        ):
            with self.subTest(bad=bad), self.assertRaises(advise.AdviseError):
                advise.validate_interactions({"interactions": bad}, self.CLAIMS, "p1", True)

    def test_interactions_checked_are_listed_without_a_withdrawn_claim(self):
        panel = [advise.Participant("p1", "copilot", "gpt-6"), advise.Participant("p2", "claude", "opus")]
        keep = {"mechanism": "boot", "settings": ["a", "b"], "precedence": "a wins", "effect": "cancels", "claim": "C1"}
        gone = {"mechanism": "sysctl", "settings": ["c", "d"], "precedence": "d", "effect": "weakens", "claim": "C2"}
        initial = {"p1": {"interactions": [keep, gone]}, "p2": {}}
        text = "\n".join(advise.render_interactions(panel, initial, {"P1:C2": {"status": "withdrawn"}}))
        self.assertIn("| boot | a, b | a wins | cancels | P1:C1 |", text)
        self.assertNotIn("c, d", text)

    def test_groups_two_positions_both_checked_are_one_row(self):
        panel = [advise.Participant("p1", "copilot", "gpt-6"), advise.Participant("p2", "claude", "opus")]

        def row(mechanism, settings, effect, claim):
            return {"mechanism": mechanism, "settings": settings, "precedence": mechanism + " wins",
                    "effect": effect, "claim": claim}  # fmt: skip

        redirects = ["net.ipv4.conf.all.shared_media=1", "net.ipv4.conf.default.secure_redirects=0",
                     "net.ipv4.conf.all.accept_redirects=0"]  # fmt: skip
        initial = {
            "p1": {"interactions": [
                row("redirects", redirects, "overrides", "C9"),
                row("core", ["kernel.core_pattern=|/bin/false", "kernel.core_uses_pid=1", "Storage=none"],
                    "overrides", "C12"),
            ]},
            "p2": {"interactions": [
                row("icmp", ["net.ipv4.conf.*.shared_media=1", "net.ipv4.conf.{all,default}.secure_redirects=0",
                             "net.ipv4.conf.*.accept_redirects=0"], "cancels", "C14"),
                row("dumps", ["kernel.core_pattern=|/bin/false", "fs.suid_dumpable=0", "coredump.conf Storage=none"],
                    "overrides", "C24"),
                row("writers", ["zz-main-hardening.conf", "kernel.core_pattern=|/bin/false"], "none", "C22"),
            ]},
        }  # fmt: skip
        status = {"P2:C14": {"status": "corrected"}}
        lines = [line for line in advise.render_interactions(panel, initial, status) if line.startswith("| ")][1:]
        self.assertEqual(len(lines), 3)
        self.assertIn(
            "| redirects | " + ", ".join(redirects) + ", net.ipv4.conf.*.shared_media=1, "
            "net.ipv4.conf.{all,default}.secure_redirects=0, net.ipv4.conf.*.accept_redirects=0 "
            "| P1: redirects wins P2: icmp wins "
            "| overrides (P1), cancels (P2) | P1:C9, P2:C14 (corrected) |",
            lines,
        )
        self.assertIn("| overrides | P1:C12, P2:C24 |", lines[1])
        self.assertIn("fs.suid_dumpable=0", lines[1])
        self.assertIn("| writers | zz-main-hardening.conf", lines[2])

    def test_a_setting_needs_an_interaction_claim_and_the_distribution_default(self):
        found = advise.validate_settings(self.setting(), self.BENCHMARKS, self.CLAIMS, "p1")[0]
        self.assertEqual(found["interaction_claim"], "C1")
        self.assertEqual(found["distribution_default"], {"status": "on", "detail": "Ubuntu 26.04", "claim": "C1"})
        self.assertEqual(found["coverage"]["CIS"]["evidence"], "mapping")
        unknown = self.setting({"distribution_default": {"status": "unknown"}})
        self.assertEqual(
            advise.validate_settings(unknown, self.BENCHMARKS, self.CLAIMS, "p1")[0]["distribution_default"],
            {"status": "unknown"},
        )
        for bad in (
            {"interaction_claim": None},
            {"interaction_claim": "C3"},
            {"interaction_claim": "C4"},
            {"interaction_claim": "C9"},
            {"distribution_default": None},
            {"distribution_default": {"status": "maybe"}},
            {"distribution_default": {"status": "on", "detail": "Ubuntu"}},
            {"distribution_default": {"status": "on", "claim": "C1"}},
            {"distribution_default": {"status": "on", "detail": "Ubuntu", "claim": "C9"}},
        ):
            with self.subTest(bad=bad), self.assertRaises(advise.AdviseError):
                advise.validate_settings(self.setting(bad), self.BENCHMARKS, self.CLAIMS, "p1")
        missing = self.setting()
        del missing["settings"][0]["interaction_claim"]
        with self.assertRaises(advise.AdviseError):
            advise.validate_settings(missing, self.BENCHMARKS, self.CLAIMS, "p1")

    def test_a_setting_one_model_shows_as_required_is_reported_as_disputed(self):
        panel = [advise.Participant("p1", "copilot", "gpt-6"), advise.Participant("p2", "claude", "opus")]
        beyond = {"status": "not_required", "claim": "C1", "version": "DISA RHEL 10 V1R3"}
        required = {"status": "required", "claim": "C2", "version": "DISA RHEL 10 V1R3, V-281303"}
        initial = {
            "p1": {"settings": [{"name": "init_on_free=1", "coverage": {"DISA STIG": beyond}}]},
            "p2": {"settings": [{"name": "Init_on_free=1", "coverage": {"DISA STIG": required}}]},
        }
        rows = advise.settings_coverage(panel, initial)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["disputed"])
        text = "\n".join(advise.render_settings(["DISA STIG"], rows))
        self.assertIn("not required per P1:C1 (DISA RHEL 10 V1R3)", text)
        self.assertIn("required per P2:C2 (DISA RHEL 10 V1R3, V-281303)", text)
        self.assertIn("| yes |", text)
        self.assertIn("A setting any model shows as required is not beyond that benchmark", text)

    def test_unchecked_is_not_beyond_and_a_partly_checked_setting_is_flagged(self):
        panel = [advise.Participant("p1", "copilot", "gpt-6"), advise.Participant("p2", "claude", "opus")]
        no = {"status": "not_required", "claim": "C1", "version": "v"}
        yes = {"status": "required", "claim": "C2", "version": "v"}
        unknown = {"status": "unknown"}
        initial = {
            "p1": {"settings": [{"name": "a", "coverage": {"CIS": no, "DISA": yes}},
                                {"name": "b", "coverage": {"CIS": no, "DISA": no}}]},
            "p2": {"settings": [{"name": "a", "coverage": {"CIS": unknown, "DISA": unknown}},
                                {"name": "b", "coverage": {"CIS": no, "DISA": no}}]},
        }  # fmt: skip
        rows = {row["name"]: row for row in advise.settings_coverage(panel, initial)}
        self.assertEqual(rows["a"]["may_be_called_beyond"], [])
        self.assertTrue(rows["a"]["partly_checked"])
        self.assertFalse(rows["a"]["disputed"])
        self.assertEqual(rows["b"]["may_be_called_beyond"], ["CIS", "DISA"])
        text = "\n".join(advise.render_settings(["CIS", "DISA"], list(rows.values())))
        self.assertIn("| one position has not checked |", text)

    def coverage(self, first, second=()):
        """Rows by name, for settings given as (name, CIS status) or (name, CIS status, held claim)."""
        panel = [advise.Participant("p1", "copilot", "gpt-6"), advise.Participant("p2", "claude", "opus")]

        def setting(name, status, held=None):
            report = {"status": status, "claim": "C1", "version": "v"}
            return {"name": name, "coverage": {"CIS": report}, **({"held": "yes", "held_claim": held} if held else {})}

        initial = {
            "p1": {"settings": [setting(*item) for item in first]},
            "p2": {"settings": [setting(*item) for item in second]},
        }
        return {row["name"]: row for row in advise.settings_coverage(panel, initial)}

    def test_a_setting_gives_its_value_apart_from_its_name(self):
        for given, value in (("1", "1"), (" 1 ", "1"), (1, "1"), ("", "")):
            with self.subTest(given=given):
                found = advise.validate_settings(self.setting({"value": given}), self.BENCHMARKS, self.CLAIMS, "p1")
                self.assertEqual((found[0]["name"], found[0]["value"]), ("init_on_free", value))
        rule = {"name": "-a always,exit -F arch=b64 -S mount", "value": ""}
        self.assertEqual(
            advise.validate_settings(self.setting(rule), self.BENCHMARKS, self.CLAIMS, "p1")[0]["name"], rule["name"]
        )
        for bad in (
            {"value": None}, {"value": True}, {"value": ["1"]}, {"name": "init_on_free=1"},
            {"name": "init_on_free = 1", "value": ""}, {"name": "PermitRootLogin no", "value": "no"},
            {"name": "k.r: 2", "value": "2"}, {"name": "PermitRootLogin: no", "value": ""},
            {"name": "sysctl k.r: 2", "value": ""}, {"name": "/tmp: noexec", "value": ""},
        ):  # fmt: skip
            with self.subTest(bad=bad), self.assertRaises(advise.AdviseError):
                advise.validate_settings(self.setting(bad), self.BENCHMARKS, self.CLAIMS, "p1")
        sudo_rule = {"name": "%wheel ALL=(ALL) NOPASSWD: ALL", "value": ""}
        advise.validate_settings(self.setting(sudo_rule), self.BENCHMARKS, self.CLAIMS, "p1")

    def test_rows_use_the_value_field_and_a_saved_position_without_one_is_still_read(self):
        no = {"CIS": {"status": "not_required", "claim": "C1", "version": "v"}}
        panel = [advise.Participant("p1", "copilot", "gpt-6"), advise.Participant("p2", "claude", "opus")]
        for first, second, rows in (
            (("/sys/kernel/mm/ksm/run", "0"), ("/sys/kernel/mm/ksm/run", "1"), [True, True]),
            (("/sys/kernel/mm/ksm/run=0", None), ("/sys/kernel/mm/ksm/run", "0"), [False]),
            (("UMASK", "077"), ("PASS_MAX_DAYS", "365"), [False, False]),
            (("login.defs: UMASK 077", None), ("login.defs: PASS_MAX_DAYS 365", None), [False, False]),
            (("/tmp noexec", ""), ("/tmp nosuid", ""), [False, False]),
        ):
            with self.subTest(first=first, second=second):
                initial = {
                    member.name: {
                        "settings": [{"name": name, "coverage": no} | ({} if value is None else {"value": value})]
                    }
                    for member, (name, value) in zip(panel, (first, second), strict=True)
                }
                self.assertEqual([row["disputed"] for row in advise.settings_coverage(panel, initial)], rows)

    def test_a_value_left_in_the_name_is_matched_to_the_setting_another_model_gave_it_for(self):
        held = {"name": "PermitRootLogin", "value": "no", "held": "yes", "held_claim": "C2",
                "coverage": {"CIS": {"status": "required", "claim": "C1", "version": "v"}}}  # fmt: skip
        panel = [advise.Participant("p1", "copilot", "gpt-6"), advise.Participant("p2", "claude", "opus")]

        def rows(name):
            new = {"name": name, "value": "", "held": "no",
                   "coverage": {"CIS": {"status": "not_required", "claim": "C1", "version": "v"}}}  # fmt: skip
            found = []
            for first, second in ((held, new), (new, held)):
                initial = {"p1": {"settings": [first]}, "p2": {"settings": [second]}}
                found.append(advise.settings_coverage(panel, initial))
            return found

        for name in ("PermitRootLogin: no", "permitrootlogin no", "PermitRootLogin:no", "sshd PermitRootLogin=no"):
            for found in rows(name):
                with self.subTest(name=name):
                    self.assertEqual([row["name"] for row in found], ["PermitRootLogin=no"])
                    self.assertTrue(found[0]["disputed"] and found[0]["held_by"])
                    self.assertEqual(found[0]["may_be_called_beyond"], [])
        for name in (
            "PermitRootLogin nobody", "XPermitRootLogin no", "Match User x PermitRootLogin no",
            "backup.service PermitRootLogin=no",
        ):  # fmt: skip
            for found in rows(name):
                with self.subTest(name=name):
                    self.assertEqual(len(found), 2)

    def test_a_value_left_in_the_name_joins_the_exact_setting_before_one_without_the_tool(self):
        def setting(name, value, status):
            return {"name": name, "value": value, "held": "no",
                    "coverage": {"CIS": {"status": status, "claim": "C1", "version": "v"}}}  # fmt: skip

        panel = [advise.Participant("p1", "copilot", "gpt-6"), advise.Participant("p2", "claude", "opus")]
        short = [setting("k.r", "2", "required")]
        full = [setting("sysctl k.r", "2", "not_required"), setting("sysctl k.r=2", "", "not_required")]
        for first, second in ((short, full), (full, short)):
            found = advise.settings_coverage(panel, {"p1": {"settings": first}, "p2": {"settings": second}})
            with self.subTest(first=first[0]["name"]):
                self.assertEqual({row["name"] for row in found}, {"k.r=2", "sysctl k.r=2"})
                self.assertFalse(any(row["disputed"] for row in found))

    def test_the_same_value_written_differently_is_one_row(self):
        rows = self.coverage([("k.r=2", "not_required")], [("K.r = 2", "required")])
        self.assertEqual(list(rows), ["k.r=2"])
        self.assertTrue(rows["k.r=2"]["disputed"])
        self.assertEqual(rows["k.r=2"]["may_be_called_beyond"], [])

    def test_different_values_from_different_models_are_separate_disputed_rows(self):
        rows = self.coverage([("k.r=2", "required"), ("other=1", "required")], [("k.r=1", "required")])
        self.assertEqual({name: row["disputed"] for name, row in rows.items()},
                         {"k.r=2": True, "k.r=1": True, "other=1": False})  # fmt: skip
        self.assertEqual(list(rows), ["k.r=2", "k.r=1", "other=1"])
        self.assertEqual(rows["k.r=2"]["see_also"], ["k.r=1"])

    def test_a_name_without_a_value_is_compared_with_every_value(self):
        rows = self.coverage([("k.r", "not_required")], [("k.r=2", "required")])
        self.assertEqual([row["disputed"] for row in rows.values()], [True, True])
        self.assertEqual(rows["k.r"]["may_be_called_beyond"], [])
        agreed = self.coverage([("k.r", "required")], [("k.r=2", "required")])
        self.assertEqual([row["disputed"] for row in agreed.values()], [False, False])

    def test_no_value_is_beyond_a_benchmark_that_requires_the_setting(self):
        rows = self.coverage([("k.o=on", "not_required")], [("k.o=1", "required")])
        self.assertEqual(rows["k.o=on"]["may_be_called_beyond"], [])

    def test_no_value_is_beyond_a_benchmark_that_a_model_could_not_check_for_the_setting(self):
        for names in (("k.r", "k.r=2"), ("k.r=1", "k.r=2")):
            with self.subTest(names=names):
                rows = self.coverage([(names[0], "not_required")], [(names[1], "unknown")])
                self.assertEqual([row["may_be_called_beyond"] for row in rows.values()], [[], []])
                self.assertEqual([row["partly_checked"] for row in rows.values()], [True, True])

    def test_a_setting_held_at_an_unknown_value_is_not_shown_as_new(self):
        for held, new in (("k.r", "k.r=2"), ("k.r=2", "k.r")):
            with self.subTest(held=held):
                rows = self.coverage([(held, "not_required", "C2")], [(new, "not_required")])
                self.assertEqual((rows[held]["maybe_held_by"], rows[new]["maybe_held_by"]), ([], ["P1:C2"]))
                text = "\n".join(advise.render_settings(["CIS"], list(rows.values())))
                self.assertIn(f"| {new} (may already be set: P1:C2; see also {held}) |", text)
        known = self.coverage([("k.r=1", "required", "C2")], [("k.r=2", "required")])
        self.assertEqual(known["k.r=2"]["maybe_held_by"], [])

    def test_two_models_giving_a_benchmark_two_required_values_is_a_dispute(self):
        rows = self.coverage([("k.r=1", "required", "C2")], [("k.r=2", "required")])
        self.assertEqual([row["disputed"] for row in rows.values()], [True, True])

    def test_mount_options_of_one_path_do_not_dispute_each_other(self):
        rows = self.coverage([("/tmp: noexec", "required")], [("/tmp: nosuid", "required")])
        self.assertEqual([(row["disputed"], row["see_also"]) for row in rows.values()], [(False, []), (False, [])])

    def test_a_new_value_for_a_held_setting_is_a_candidate_and_no_dispute(self):
        held, new = ("k.r=1", "required", "C2"), ("k.r=2", "not_required")
        for first, second in (([held], [new]), ([held, new], [])):
            with self.subTest(second=second):
                rows = self.coverage(first, second)
                self.assertEqual((rows["k.r=1"]["held_by"], rows["k.r=2"]["held_by"]), (["P1:C2"], []))
                self.assertEqual([row["disputed"] for row in rows.values()], [False, False])
                text = "\n".join(advise.render_settings(["CIS"], list(rows.values())))
                self.assertIn("| k.r=2 (see also k.r=1) |", text)
                self.assertIn("| k.r=1 (already set: P1:C2; see also k.r=2) | required per P1:C1", text)
                self.assertIn("- k.r=1 (P1:C2)", text)

    def test_a_report_on_a_withdrawn_claim_is_never_cited(self):
        panel = [advise.Participant("p1", "copilot", "gpt-6"), advise.Participant("p2", "claude", "opus")]
        no = {"status": "not_required", "claim": "C1", "version": "v"}
        yes = {"status": "required", "claim": "C2", "version": "v"}
        initial = {
            "p1": {"settings": [{"name": "a", "coverage": {"DISA": no}}]},
            "p2": {"settings": [{"name": "a", "coverage": {"DISA": no}}, {"name": "b", "coverage": {"DISA": yes}}]},
        }
        status = {"P1:C1": {"status": "withdrawn"}, "P2:C2": {"status": "withdrawn"}}
        rows = {row["name"]: row for row in advise.settings_coverage(panel, initial, status)}
        self.assertEqual(rows["a"]["may_be_called_beyond"], [])
        self.assertEqual(rows["b"]["coverage"]["DISA"], [{"by": "P2", "status": "unknown", "claim_withdrawn": True}])
        text = "\n".join(advise.render_settings(["DISA"], list(rows.values())))
        self.assertIn("unknown per P1 (its claim was withdrawn)", text)
        self.assertIn("unknown per P2 (its claim was withdrawn)", text)
        self.assertNotIn("P2:C2", text)
        self.assertNotIn("P1:C1", text)

    def test_a_disproof_that_only_corrects_a_date_leaves_the_requirement_standing(self):
        panel = [advise.Participant("p1", "copilot", "gpt-6"), advise.Participant("p2", "claude", "opus")]
        required = {"status": "required", "claim": "C4", "version": "RHEL 10 STIG, V-281303", "evidence": "publisher"}
        setting = {"name": "init_on_free=1", "coverage": {"STIG": required}}
        initial = {"p1": {"settings": []}, "p2": {"settings": [setting]}}
        attack = {
            "claim": "P2:C4", "verdict": "disproved", "because": "The page shows another date.",
            "instead": "The finding requires init_on_free=1 and is dated 2026-09-17.", "risk": "r", "evidence": "e",
        }

        def statuses(answer):
            with tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                for name, challenges in (("p1", [attack]), ("p2", [])):
                    (directory / name).mkdir()
                    advise.write_json(directory / name / "disproof.json", {"challenges": challenges})
                final = {"p1": {"replies": []}, "p2": {"replies": [{"claim": "P2:C4"} | answer]}}
                return advise.claim_statuses(directory, panel, final)

        corrected = statuses({"verdict": "correct", "reason": "The date was wrong.", "corrected": "Dated 2026-09-17."})
        self.assertEqual(corrected["P2:C4"]["status"], "corrected")
        self.assertEqual(corrected["P2:C4"]["corrected_text"], "Dated 2026-09-17.")
        report = advise.settings_coverage(panel, initial, corrected)[0]["coverage"]["STIG"][0]
        self.assertEqual((report["status"], report["claim"]), ("required", "C4"))
        text = "\n".join(advise.render_settings(["STIG"], advise.settings_coverage(panel, initial, corrected)))
        self.assertIn("required per P2:C4", text)
        conceded = statuses({"verdict": "concede", "reason": "Wrong."})
        self.assertEqual(conceded["P2:C4"]["status"], "withdrawn")
        gone = advise.settings_coverage(panel, initial, conceded)[0]["coverage"]["STIG"][0]
        self.assertEqual(gone["status"], "unknown")

    def test_a_correction_needs_the_new_text(self):
        claims = {"P2": {"C4"}}
        good = {"replies": [{"claim": "P2:C4", "verdict": "correct", "reason": "Wrong date.", "corrected": "New."}]}
        self.assertEqual(advise.validate_replies(good, {"P2:C4"}, claims, "p2")[0]["corrected"], "New.")
        bad = {"replies": [{"claim": "P2:C4", "verdict": "correct", "reason": "Wrong date."}]}
        with self.assertRaises(advise.AdviseError):
            advise.validate_replies(bad, {"P2:C4"}, claims, "p2")

    def test_a_correction_of_a_claim_an_interaction_cites_re_states_the_interaction(self):
        claims = {"P2": {"C4"}}
        row = {"mechanism": "slab", "settings": ["slub_debug=P", "init_on_free=1"], "precedence": "p",
               "effect": "weakens"}  # fmt: skip
        reply = {"claim": "P2:C4", "verdict": "correct", "reason": "Not on 6.12.", "corrected": "Only before 6.12."}
        found = advise.validate_replies(
            {"replies": [reply | {"interactions": [row]}]}, {"P2:C4"}, claims, "p2", restate={"P2:C4": 1}
        )
        self.assertEqual(found[0]["interactions"], [row])
        for bad in (reply, reply | {"interactions": [row, row]}, reply | {"interactions": [row | {"effect": "x"}]}):
            with self.subTest(bad=bad), self.assertRaises(advise.AdviseError):
                advise.validate_replies({"replies": [bad]}, {"P2:C4"}, claims, "p2", restate={"P2:C4": 1})
        with self.assertRaises(advise.AdviseError):
            advise.validate_replies({"replies": [reply | {"interactions": [row]}]}, {"P2:C4"}, claims, "p2")

    def test_a_re_stated_interaction_replaces_the_old_row(self):
        panel = [advise.Participant("p1", "copilot", "gpt-6"), advise.Participant("p2", "claude", "opus")]
        old = {"mechanism": "slab", "settings": ["a", "b"], "precedence": "always", "effect": "cancels", "claim": "C4"}
        kept = {"mechanism": "boot", "settings": ["c", "d"], "precedence": "c", "effect": "none", "claim": "C5"}
        new = {"mechanism": "slab", "settings": ["a", "b"], "precedence": "before 6.12", "effect": "weakens"}
        initial = {"p1": {}, "p2": {"interactions": [old, kept]}}
        final = {"p1": {"replies": []}, "p2": {"replies": [{"claim": "P2:C4", "verdict": "correct",
                                                             "interactions": [new]}]}}  # fmt: skip
        status = {"P2:C4": {"status": "corrected"}}
        text = "\n".join(advise.render_interactions(panel, initial, status, final))
        self.assertIn("| slab | a, b | before 6.12 | weakens | P2:C4 (corrected, re-stated) |", text)
        self.assertIn("| boot | c, d | c | none | P2:C5 |", text)
        self.assertNotIn("always", text)

    def test_a_setting_the_collection_already_sets_is_listed_apart_from_the_candidates(self):
        panel = [advise.Participant("p1", "copilot", "gpt-6")]
        no = {"status": "not_required", "claim": "C1", "version": "v"}
        initial = {"p1": {"settings": [
            {"name": "lockdown", "held": "yes", "held_claim": "C3", "coverage": {"CIS": no}},
            {"name": "slab_nomerge", "held": "no", "coverage": {"CIS": no}},
        ]}}  # fmt: skip
        text = "\n".join(advise.render_settings(["CIS"], advise.settings_coverage(panel, initial)))
        self.assertIn("| slab_nomerge |", text)
        self.assertNotIn("| lockdown |", text)
        self.assertIn("- lockdown (P1:C3)", text)

    def test_held_is_validated(self):
        base = self.setting()["settings"][0]
        with self.assertRaises(advise.AdviseError):
            advise.validate_settings({"settings": [base | {"held": "maybe"}]}, self.BENCHMARKS, self.CLAIMS, "p1")
        with self.assertRaises(advise.AdviseError):
            advise.validate_settings({"settings": [base | {"held": "yes"}]}, self.BENCHMARKS, self.CLAIMS, "p1")
        with self.assertRaises(advise.AdviseError):
            advise.validate_settings(
                {"settings": [base | {"held": "yes", "held_claim": "C3"}]}, self.BENCHMARKS, self.CLAIMS, "p1"
            )
        found = advise.validate_settings(
            {"settings": [base | {"held": "yes", "held_claim": "C1"}]}, self.BENCHMARKS, self.CLAIMS, "p1"
        )
        self.assertEqual((found[0]["held"], found[0]["held_claim"]), ("yes", "C1"))
        default = advise.validate_settings(self.setting(), self.BENCHMARKS, self.CLAIMS, "p1")
        self.assertEqual(default[0]["held"], "unknown")

    def test_the_frame_names_the_benchmarks(self):
        data = {"sub_questions": ["a?", "b?", "c?"], "benchmarks": [" CIS ", "DISA STIG", "CIS"]}
        self.assertEqual(advise.validate_frame(data, False)["benchmarks"], ["CIS", "DISA STIG"])
        self.assertEqual(advise.validate_frame({"sub_questions": ["a?", "b?", "c?"]}, False)["benchmarks"], [])
        with self.assertRaises(advise.AdviseError):
            advise.validate_frame(data | {"benchmarks": "CIS"}, False)


class UnsupportedTest(unittest.TestCase):
    CLAIMS: ClassVar = {"P1": {"C1"}, "P2": {"C1", "C2"}}

    def test_a_claim_the_check_could_not_confirm_cannot_stand(self):
        stands = {"claim": "P2:C2", "verdict": "stands", "reason": "The cited source was unavailable."}
        other = {"claim": "P2:C1", "verdict": "stands", "reason": "Held."}
        expected = {"P2:C1", "P2:C2"}
        with self.assertRaises(advise.AdviseError):
            advise.validate_challenges({"challenges": [other, stands]}, expected, self.CLAIMS, "p1", {"P2:C2"})
        unsupported = {"claim": "P2:C2", "verdict": "unsupported", "because": "Unreadable.", "check": "Read mm_init.c."}
        found = advise.validate_challenges({"challenges": [other, unsupported]}, expected, self.CLAIMS, "p1", {"P2:C2"})
        self.assertEqual(found[1]["verdict"], "unsupported")

    def test_unverified_claims_are_those_without_a_found_quote_or_a_passed_command(self):
        with tempfile.TemporaryDirectory() as temporary:
            ask = make_ask(Path(temporary), ("claude:opus", "copilot:gpt-6"))
            claims = [
                {"id": f"C{n}", "text": "t", "confidence": "Unsourced", "load_bearing": bearing}
                for n, bearing in ((1, True), (2, True), (3, True), (4, False))
            ]
            results = {
                "C1": {"evidence": "source-unreadable", "command": {"status": "none"}},
                "C2": {"evidence": "quote-found", "command": {"status": "none"}},
                "C3": {"evidence": "unsourced", "command": {"status": "passed"}},
                "C4": {"evidence": "unsourced", "command": {"status": "none"}},
            }
            for member in ask.panel:
                (ask.dir / member.name).mkdir()
                advise.write_json(ask.dir / member.name / "claims.json", {"claims": claims})
                advise.write_json(ask.dir / member.name / "checks.json", {"results": results})
            self.assertEqual(ask.unverified_claims(), {"P1:C1", "P2:C1"})
            self.assertEqual(ask.confirmed_claims(), {"P1:C2", "P1:C3", "P2:C2", "P2:C3"})

    def test_unsupported_needs_the_reason_and_the_check_that_would_settle_it(self):
        unsupported = {
            "claim": "P2:C2", "verdict": "unsupported", "because": "The source is silent.", "check": "Boot 6.12.",
        }  # fmt: skip
        stands = {"claim": "P2:C1", "verdict": "stands", "reason": "Held."}
        expected = {"P2:C1", "P2:C2"}
        found = advise.validate_challenges({"challenges": [stands, unsupported]}, expected, self.CLAIMS, "p1")
        self.assertEqual(found[1]["check"], "Boot 6.12.")
        for bad in (unsupported | {"check": ""}, {k: v for k, v in unsupported.items() if k != "because"}):
            with self.subTest(bad=bad), self.assertRaises(advise.AdviseError):
                advise.validate_challenges({"challenges": [stands, bad]}, expected, self.CLAIMS, "p1")

    def statuses(self, verdict, answer):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            panel = [advise.Participant("p1", "claude", "opus"), advise.Participant("p2", "copilot", "gpt-6")]
            attack = {"claim": "P2:C1", "verdict": verdict, "because": "b", "instead": "i", "risk": "r",
                      "evidence": "my reading", "check": "Boot a 6.12 kernel."}  # fmt: skip
            (root / "p1").mkdir()
            (root / "p2").mkdir()
            advise.write_json(root / "p1" / "disproof.json", {"challenges": [attack]})
            advise.write_json(root / "p2" / "disproof.json", {"challenges": []})
            replies = [{"claim": "P2:C1", "verdict": answer, "reason": "r", "evidence": "my reading"}] if answer else []
            final = {"p1": {"replies": []}, "p2": {"replies": replies}}
            return advise.claim_statuses(root, panel, final), advise.render_disproof(root, panel, final)

    def test_an_attack_that_only_shows_the_source_is_silent_does_not_remove_the_claim(self):
        for answer in ("concede", "defend", None):
            with self.subTest(answer=answer):
                found, shown = self.statuses("unsupported", answer)
                self.assertEqual(found["P2:C1"]["status"], "open")
                self.assertEqual(found["P2:C1"]["checks_that_would_settle_it"], ["Boot a 6.12 kernel."])
                text = "\n".join(shown)
                self.assertIn("0 of 1 attempts to disprove", text)
                self.assertIn("- **Check that would settle it:** Boot a 6.12 kernel.", text)

    def test_a_disproof_whose_quote_the_check_did_not_find_counts_as_unsupported(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            panel = [advise.Participant("p1", "claude", "opus"), advise.Participant("p2", "copilot", "gpt-6")]
            (root / "p1" / "sources").mkdir(parents=True)
            (root / "p2").mkdir()
            (root / "p1" / "sources" / "ab12.txt").write_text("The setting is off by default.")
            attack = {
                "claim": "P2:C1", "verdict": "disproved", "because": "b", "instead": "i", "risk": "r",
                "evidence": 'positions/P1/sources/ab12.txt: "the setting is on by default"',
            }  # fmt: skip
            advise.write_json(root / "p1" / "disproof.json", {"challenges": [attack]})
            advise.write_json(root / "p2" / "disproof.json", {"challenges": []})
            final = {"p1": {"replies": []}, "p2": {"replies": []}}
            found = advise.claim_statuses(root, panel, final)["P2:C1"]
            text = "\n".join(advise.render_disproof(root, panel, final))
        self.assertEqual(found["status"], "open")
        self.assertEqual((found["disproved_by"], found["unsupported_by"]), ([], ["P1"]))
        self.assertEqual(found["checks_that_would_settle_it"], [advise.UNFOUND_QUOTE_CHECK])
        self.assertIn("0 of 1 attempts to disprove", text)
        self.assertIn("1 found only", text)
        self.assertIn("### P2:C1, disproved by P1, counted as unsupported", text)
        self.assertIn("positions/P1/sources/ab12.txt (quote-missing)", text)

    def test_only_a_conceded_disproof_withdraws_a_claim(self):
        self.assertEqual(self.statuses("disproved", "concede")[0]["P2:C1"]["status"], "withdrawn")
        self.assertEqual(self.statuses("disproved", "defend")[0]["P2:C1"]["status"], "contested")
        self.assertEqual(self.statuses("disproved", None)[0]["P2:C1"]["status"], "contested")


class WebEvidenceTest(unittest.TestCase):
    def test_a_page_cited_in_a_reply_is_fetched_and_its_quote_looked_up(self):
        advise._PAGES.clear()
        evidence = 'https://kernel.example/slub.c: "no_hash_pointers_enable() is called when slub_debug is set"'
        page = "In kmem_cache_init(), no_hash_pointers_enable() is called when slub_debug is set by any flag."
        with mock.patch.object(advise.cc, "fetch_url", return_value=page) as fetch:
            lines = advise.quoted_evidence(evidence, Path("/nowhere"))
            self.assertEqual(lines, ["  - https://kernel.example/slub.c (quote-found)"])
            advise.quoted_evidence(evidence, Path("/nowhere"))
        fetch.assert_called_once()
        advise._PAGES.clear()
        with mock.patch.object(advise.cc, "fetch_url", side_effect=advise.cc.SourceError("down")):
            lines = advise.quoted_evidence(evidence, Path("/nowhere"))
            self.assertEqual(lines, ["  - https://kernel.example/slub.c (source-unreadable)"])
        advise._PAGES.clear()

    def test_a_short_quote_in_a_reply_is_looked_up_as_whole_words(self):
        advise._PAGES.clear()
        evidence = 'https://stigaview.example/rhel9: "2024-07-17"'
        with mock.patch.object(advise.cc, "fetch_url", return_value="V2R1 released 2024-07-17 by DISA."):
            lines = advise.quoted_evidence(evidence, Path("/nowhere"))
        advise._PAGES.clear()
        self.assertEqual(lines, ["  - https://stigaview.example/rhel9 (short-quote-found)"])

    def test_reply_sessions_have_the_web_and_no_shell(self):
        member = advise.Participant("p1", "copilot", "gpt-6")
        command = advise.panel_command(member, "prompt", True, None, 5.0)
        self.assertIn("--deny-tool=shell", command)
        self.assertTrue(any("web_search" in part for part in command))
        claude = advise.panel_command(advise.Participant("p2", "claude", "opus"), "prompt", True, None, 5.0)
        self.assertTrue(any("WebSearch" in part for part in claude))
        self.assertFalse(any("Bash" in part for part in claude))


class SavedSourceChecksTest(unittest.TestCase):
    def test_the_summary_gets_the_status_of_each_quoted_saved_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            panel = [advise.Participant("p1", "claude", "opus"), advise.Participant("p2", "copilot", "gpt-6")]
            (root / "p1" / "sources").mkdir(parents=True)
            (root / "p2").mkdir()
            (root / "p1" / "sources" / "ab12.txt").write_text("The amendment is still a draft.")
            disproved = {
                "claim": "P1:C1", "verdict": "disproved", "because": "b", "instead": "i", "risk": "r",
                "evidence": 'positions/P1/sources/ab12.txt: "The amendment is still a draft."',
            }  # fmt: skip
            advise.write_json(root / "p1" / "disproof.json", {"challenges": []})
            advise.write_json(root / "p2" / "disproof.json", {"challenges": [disproved]})
            defence = {
                "claim": "P1:C1", "verdict": "defend", "reason": "No.",
                "evidence": 'positions/P1/sources/ab12.txt: "the amendment was adopted in full"',
            }  # fmt: skip
            final = {"p1": {"replies": [defence]}, "p2": {"replies": []}}
            found = advise.saved_source_checks(root, panel, final)
            self.assertEqual(
                [(item["kind"], item["by"], item["about"], item["status"]) for item in found],
                [("defence", "P1", "P1:C1", "quote-missing"), ("disproof", "P2", "P1:C1", "quote-found")],
            )


class QuotedEvidenceTest(unittest.TestCase):
    def test_cited_claims_and_saved_sources_are_quoted_and_looked_up(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "p2" / "sources").mkdir(parents=True)
            (root / "p2" / "sources" / "ab12.txt").write_text("The kernel enabled Landlock by default in 7.1.")
            claim = {
                "id": "C1", "text": "Landlock is on by default.", "confidence": "Certain", "load_bearing": True,
                "source": {"type": "url", "location": "https://example.com", "date": "undated",
                           "quote": "The kernel enabled Landlock by default"},
            }  # fmt: skip
            advise.write_json(root / "p2" / "claims.json", {"claims": [claim]})
            checks = {"C1": {"evidence": "quote-found", "command": {"status": "none"}}}
            advise.write_json(root / "p2" / "checks.json", {"results": checks})
            lines = advise.quoted_evidence(
                'P2:C1 and positions/P2/sources/ab12.txt: "kernel removed Landlock entirely"', root
            )
            self.assertEqual(lines, [
                "  - P2:C1 (Certain, quote-found, command none): Landlock is on by default.",
                "    > The kernel enabled Landlock by default",
                "  - positions/P2/sources/ab12.txt (quote-missing)",
            ])  # fmt: skip
            self.assertNotIn("kernel removed Landlock entirely", "\n".join(lines[3:]))
            self.assertIn("no such saved source", advise.quoted_evidence("positions/P2/sources/zz.txt: “x”", root)[0])
            self.assertIn("model judgement", advise.quoted_evidence("I think so.", root)[0])


class ChallengeTest(unittest.TestCase):
    CLAIMS: ClassVar = {"P1": {"C1"}, "P2": {"C1", "C2"}}

    def test_every_claim_gets_one_verdict_and_disproof_needs_evidence(self):
        stands = {"claim": "P2:C1", "verdict": "stands", "reason": "Held."}
        disproved = {
            "claim": "P2:C2", "verdict": "disproved", "because": "b", "instead": "i",
            "risk": "r", "evidence": "P1:C1",
        }  # fmt: skip
        expected = {"P2:C1", "P2:C2"}
        found = advise.validate_challenges(
            {"challenges": [stands, disproved]}, expected, self.CLAIMS, "p1"
        )
        self.assertEqual([item["verdict"] for item in found], ["stands", "disproved"])
        for bad in (
            [stands],
            [stands, stands],
            [stands, disproved | {"evidence": ""}],
            [stands, disproved | {"evidence": "P1:C9"}],
            [stands, disproved | {"verdict": "unsure"}],
            [stands, disproved | {"verdict": ["disproved"]}],
            [stands, disproved | {"claim": ["P2:C2"]}],
            [stands, disproved | {"claim": {"id": "P2:C2"}}],
        ):
            with self.subTest(bad=bad), self.assertRaises(advise.AdviseError):
                advise.validate_challenges({"challenges": bad}, expected, self.CLAIMS, "p1")

    def test_a_disproof_needs_a_quote_or_a_confirmed_claim(self):
        stands = {"claim": "P2:C1", "verdict": "stands", "reason": "Held."}
        disproved = {
            "claim": "P2:C2", "verdict": "disproved", "because": "b", "instead": "i", "risk": "r", "evidence": "",
        }  # fmt: skip
        expected = {"P2:C1", "P2:C2"}
        for evidence in (
            "P1:C1; roles/ufw/defaults/main.yml sets ufw_ports: [22].",
            'https://example.com/doc "the exact words"',
            "positions/P1/sources/abc.txt: “the exact words”",
        ):
            with self.subTest(evidence=evidence):
                found = advise.validate_challenges(
                    {"challenges": [stands, disproved | {"evidence": evidence}]}, expected, self.CLAIMS, "p1",
                    confirmed={"P1:C1"},
                )  # fmt: skip
                self.assertEqual(found[1]["evidence"], evidence)
        for evidence in (
            "roles/ufw/defaults/main.yml sets ufw_ports: [22].",
            "P2:C1 contradicts it.",
            "positions/P1/sources/abc.txt says otherwise.",
            "https://example.com/doc says otherwise.",
        ):
            with self.subTest(evidence=evidence), self.assertRaises(advise.AdviseError):
                advise.validate_challenges(
                    {"challenges": [stands, disproved | {"evidence": evidence}]}, expected, self.CLAIMS, "p1",
                    confirmed={"P1:C1"},
                )  # fmt: skip


class ReplyStepTest(unittest.TestCase):
    CLAIMS: ClassVar = {"P1": {"C1", "C2"}, "P2": {"C1"}}

    def test_every_disproof_is_answered_once_and_a_defence_needs_evidence(self):
        concede = {"claim": "P1:C1", "verdict": "concede", "reason": "Fair."}
        defend = {"claim": "P1:C2", "verdict": "defend", "reason": "No.", "evidence": "P2:C1"}
        expected = {"P1:C1", "P1:C2"}
        found = advise.validate_replies({"replies": [concede, defend]}, expected, self.CLAIMS, "p1")
        self.assertEqual([item["verdict"] for item in found], ["concede", "defend"])
        for bad in (
            [concede],
            [concede, concede],
            [concede, defend | {"evidence": ""}],
            [concede, defend | {"evidence": "P2:C7"}],
            [concede, defend | {"verdict": "ignore"}],
            [concede, defend | {"verdict": ["defend"]}],
            [concede, defend | {"claim": ["P1:C2"]}],
        ):
            with self.subTest(bad=bad), self.assertRaises(advise.AdviseError):
                advise.validate_replies({"replies": bad}, expected, self.CLAIMS, "p1")

    def test_only_disproofs_of_the_members_own_claims_are_sent(self):
        with tempfile.TemporaryDirectory() as temporary:
            ask = make_ask(temporary)
            disproved = {"verdict": "disproved", "because": "b", "instead": "i", "risk": "r", "evidence": "e"}
            challenges = {
                "p1": [{"claim": "P2:C1", **disproved}],
                "p2": [{"claim": "P1:C1", **disproved}, {"claim": "P3:C1", "verdict": "stands", "reason": "r"}],
                "p3": [{"claim": "P1:C1", "verdict": "stands", "reason": "r"}],
            }
            for name, items in challenges.items():
                (Path(temporary) / name).mkdir()
                advise.write_json(Path(temporary) / name / "disproof.json", {"challenges": items})
            mine = ask.disproofs_of(ask.panel[0])
            self.assertEqual([(item["claim"], item["attacked_by"]) for item in mine], [("P1:C1", "P2")])
            self.assertEqual(ask.disproofs_of(ask.panel[2]), [])


class AlignmentTest(TopicTest):
    def test_guessing_comes_first_only_when_it_is_most(self):
        self.respond("accept")
        self.assertTrue(advise.render(self.topic).startswith("**Most of this is guessing:** 1 of 1"))
        claim = {"id": "C1", "text": "x", "confidence": "Certain", "load_bearing": True}
        claim["check"] = {"argv": ["true"], "expect": ""}
        advise.write_json(self.topic / "claims.json", {"claims": [claim]})
        checks = {"C1": {"evidence": "unsourced", "command": {"status": "passed"}}}
        advise.write_json(self.topic / "checks.json", {"results": checks})
        self.assertTrue(advise.render(self.topic).startswith("# Advice"))

    def test_commit_titles_fit_80_characters(self):
        title = advise.commit_title("independent positions", "w" * 64)
        self.assertLessEqual(len(title), 80)
        self.assertEqual(advise.commit_title("draft", "t"), "Record draft for t")

    def test_premise_is_shown_first(self):
        frame = advise.validate_frame(FRAME | {"premise": "It assumes X."}, True)
        self.assertTrue(advise.format_frame(frame).startswith("Premise: It assumes X."))
        with self.assertRaises(advise.AdviseError):
            advise.validate_frame(FRAME | {"premise": 3}, True)


class AskFlowTest(unittest.TestCase):
    """Run every phase with replies supplied by the test instead of agents."""

    PANEL: ClassVar = ["claude:opus", "copilot:gpt-6", "copilot:gemini-3"]
    DEFERRED = False

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.advice = Path(temporary.name) / "advice"
        self.sessions = []
        self.prompts = {}

    def reply(self, member, command, prompt, cwd, topic_dir, phase):
        files = sorted(str(path.relative_to(cwd)) for path in Path(cwd).rglob("*") if path.is_file())
        text = "\n".join((Path(cwd) / name).read_text() for name in files)
        self.sessions.append({
            "phase": phase, "member": member.name, "files": files, "text": text, "command": command,
        })  # fmt: skip
        if phase == "disprove":
            self.prompts[member.name] = prompt
        claim = {"id": "C1", "text": "x", "confidence": "Unsourced", "load_bearing": True}
        rate = {
            "id": "C2", "text": "Rain fell on 3 of 10 comparable days.", "confidence": "Likely",
            "load_bearing": False,
            "source": {"type": "url", "location": "https://example.com", "date": "undated",
                       "quote": "Rain fell on 3 of 10 comparable days"},
        }  # fmt: skip
        number = int(member.name[1:])
        figures = {
            "probabilities": dict.fromkeys(IDS, number / 10),
            "base_rates": {key: {"events": number, "of": 20, "claim": "C2"} for key in IDS},
            "resolved": {"F2": {"answer": "no", "claim": "C2"}} if number == 1 else {},
        }
        position = f"## Answers\n\nPosition {number} [C1]."
        later = {"predictions": [prediction(n) for n in range(5)]}
        if self.DEFERRED:
            frame = FRAME | {"predictions": [], "predictions_deferred": "the candidates are not known yet"}
            independent = {"position": position, "claims": [claim]}
        else:
            frame = FRAME
            independent = {"position": position, "claims": [claim, rate], **figures}
        data = {
            "frame": frame,
            "independent": independent,
            "predictions": later,
            "estimate": {"claims": [rate], **figures},
            "disprove": {
                "challenges": [
                    {"claim": f"P{other}:C1", "verdict": "disproved", "because": "Too broad.",
                     "instead": "Narrower.", "risk": "Overreach.", "evidence": f"P{number}:C2"}
                    if other == 1 else
                    {"claim": f"P{other}:C1", "verdict": "unsupported", "because": "Unsourced.", "check": "Find one."}
                    for other in (1, 2, 3) if other != number
                ],
            },
            "reply": {
                "replies": [
                    {"claim": "P1:C1", "verdict": "defend", "reason": "Too narrow.", "evidence": "P1:C1"}
                ] if number == 1 else [
                    {"claim": f"P{number}:C1", "verdict": "concede", "reason": "Not established."}
                ],
                "position": "Final [P2:C1].", "probabilities": dict.fromkeys(IDS, 0.4),
                "changed": f"Nothing, said {member.name}.", "unresolved": f"Doubt held by {member.name}.",
            },
        }.get(phase)  # fmt: skip
        summary = (
            "I have read the files and am writing the summary now.\n<summary>\nRain is likely.\n\n"
            "## Where the Evidence Points\n\nAll.\n</summary>"
        )
        return advise.Reply(json.dumps(data) if data else summary)

    def test_summarize_asks_again_for_the_summary_only(self):
        parser = advise.build_parser()
        panel = [item for spec in self.PANEL for item in ("--with", spec)]
        args = parser.parse_args(["ask", "Will it rain?", *panel, "--no-commit"])
        result = self.advice / "will-it-rain" / "RESULT.md"
        with (
            mock.patch.object(advise, "ADVICE_DIR", self.advice),
            mock.patch.object(advise, "run_agent", self.reply),
            mock.patch.object(advise, "cost_summary", return_value="Cost: 0"),
            mock.patch.object(advise.cc, "fetch_url", return_value="Rain fell on 3 of 10 comparable days."),
            mock.patch("sys.stdin") as stdin,
            mock.patch("builtins.input", return_value="a"),
            mock.patch("builtins.print"),
        ):
            stdin.isatty.return_value = True
            advise.start_ask(args).all()
            result.write_text("stale")
            before = len(self.sessions)
            again = parser.parse_args(["summarize", "will-it-rain", "--no-commit"])
            ask = advise.load_ask(again.topic, again)
            ask.resummarize()
            self.assertEqual(ask.pending(), [])
        self.assertEqual([(item["phase"], item["member"]) for item in self.sessions[before:]], [("summary", "p2")])
        self.assertIn("Rain is likely.", result.read_text())

    def test_a_clone_asks_again_only_when_the_evidence_differs(self):
        parser = advise.build_parser()
        panel = [item for spec in self.PANEL for item in ("--with", spec)]
        args = parser.parse_args(["ask", "Will it rain?", *panel, "--no-commit"])
        folder = self.advice / "will-it-rain"
        with (
            mock.patch.object(advise, "ADVICE_DIR", self.advice),
            mock.patch.object(advise, "run_agent", self.reply),
            mock.patch.object(advise, "cost_summary", return_value="Cost: 0"),
            mock.patch.object(advise.cc, "fetch_url", return_value="Rain fell on 3 of 10 comparable days.") as fetch,
            mock.patch("sys.stdin") as stdin,
            mock.patch("builtins.input", return_value="a"),
            mock.patch("builtins.print"),
        ):
            stdin.isatty.return_value = True
            advise.start_ask(args).all()
            self.sessions.clear()
            fetch.reset_mock()
            advise.shutil.rmtree(folder / "p2" / "sources")
            advise.start_ask(args).all()
            self.assertEqual((self.sessions, fetch.call_count), ([], 1))
            self.assertTrue((folder / "p2" / "sources").is_dir())
            checks = json.loads((folder / "p2" / "checks.json").read_text())
            checks["results"]["C2"]["evidence"] = "quote-missing"
            advise.write_json(folder / "p2" / "checks.json", checks)
            advise.shutil.rmtree(folder / "p2" / "sources")
            again = parser.parse_args(["summarize", "will-it-rain", "--no-commit"])
            with self.assertRaisesRegex(advise.AdviseError, "stopped at its disprove phase"):
                advise.load_ask(again.topic, again).resummarize()
            self.assertEqual(self.sessions, [])
            advise.start_ask(args).all()
        phases = {item["phase"] for item in self.sessions}
        self.assertEqual(phases, {"disprove", "reply", "summary"})

    def test_every_phase(self):
        parser = advise.build_parser()
        panel = [item for spec in self.PANEL for item in ("--with", spec)]
        args = parser.parse_args(["ask", "Will it rain?", *panel, "--no-commit"])
        with (
            mock.patch.object(advise, "ADVICE_DIR", self.advice),
            mock.patch.object(advise, "run_agent", self.reply),
            mock.patch.object(advise, "cost_summary", return_value="Cost: 0"),
            mock.patch.object(advise.cc, "fetch_url", return_value="Rain fell on 3 of 10 comparable days."),
            mock.patch("sys.stdin") as stdin,
            mock.patch("builtins.input", return_value="a"),
            mock.patch("builtins.print"),
        ):
            stdin.isatty.return_value = True
            advise.start_ask(args).all()
            again = advise.start_ask(args)
            self.assertEqual(again.pending(), [])

        phases = [(item["phase"], item["member"]) for item in self.sessions]
        self.assertEqual(phases[0], ("frame", "p1"))
        self.assertEqual(phases[-1], ("summary", "p2"))
        summary = self.sessions[-1]["files"]
        for name in (
            "final/P1.json", "positions/P1/claims.json", "positions/P3/checks.json", "saved-source-checks.json"
        ):
            self.assertIn(name, summary)
        for item in self.sessions:
            for spec in self.PANEL:
                self.assertNotIn(spec.partition(":")[2], item["text"])
            if item["phase"] == "independent":
                self.assertEqual(item["files"], ["QUESTION.md", "frame.json"])
        replies = [item for item in self.sessions if item["phase"] == "reply"]
        self.assertEqual([item["member"] for item in replies], ["p1", "p2", "p3"])
        for item in replies:
            self.assertTrue(any(tool in " ".join(item["command"]) for tool in ("web_search", "WebSearch")))
            self.assertNotIn("Bash", " ".join(item["command"]))
        disproves = [item for item in self.sessions if item["phase"] == "disprove"]
        for item in disproves:
            self.assertFalse(any(tool in " ".join(item["command"]) for tool in ("web_search", "WebSearch")))
        self.assertIn("disproofs.json", replies[0]["files"])
        self.assertIn("positions/P1/disproof.json", replies[2]["files"])
        attack_files = [item["files"] for item in self.sessions if item["phase"] == "disprove"]
        self.assertFalse(any("disproof.json" in name for files in attack_files for name in files))
        attacks = [item for item in self.sessions if item["phase"] == "disprove"]
        self.assertIn("positions/P3/checks.json", attacks[0]["files"])
        self.assertIn("Attack each of: P2:C1, P3:C1.", attacks[0]["text"] + self.prompts["p1"])

        result = (self.advice / "will-it-rain" / "RESULT.md").read_text()
        self.assertIn("| F1 | Will thing 0 happen? |", result)
        self.assertIn("P1: 1 of 20 (P1:C2); P2: 2 of 20 (P2:C2); P3: 3 of 20 (P3:C2) | 0.20 (0.10 to 0.30) |", result)
        self.assertIn("base 1 of 20 (P1:C2), 0.10 to 0.40 | base 2 of 20 (P2:C2), 0.20 to 0.40", result)
        self.assertIn("> Doubt held by p1.", result)
        self.assertIn("> Doubt held by p3.", result)
        self.assertIn("| F2 | Will thing 1 happen? |", result)
        self.assertIn("| no median | settled: no per P1:C2 | no median |", result)
        self.assertNotIn("Already Resolved", result)
        self.assertIn("2 of 6 attempts to disprove", result)
        self.assertIn("the claim's author conceded 0", result)
        entry = (
            "### P1:C1, disproved by P2\n\n"
            "- **Because:** Too broad.\n"
            "- **Instead:** Narrower.\n"
            "- **Risk:** Overreach.\n"
            "- **Evidence:** P2:C2\n"
            "  - P2:C2 (Likely, quote-found, command none): Rain fell on 3 of 10 comparable days.\n"
            "    > Rain fell on 3 of 10 comparable days\n"
            "- **Reply (defend):** Too narrow.\n"
            "- **Reply evidence:** P1:C1\n"
            "  - P1:C1 (Unsourced, unsourced, command none): x\n"
        )
        self.assertIn(entry, result)
        self.assertIn("### P3: copilot:gemini-3", result)
        self.assertTrue(result.startswith("# Will it rain?\n\n**Most of this is guessing:** 3 of 3"))

    def test_resume_refuses_different_settings(self):
        parser = advise.build_parser()
        first = parser.parse_args(["ask", "q?", "--with", "claude:opus", "--with", "copilot:m"])
        other = parser.parse_args(["ask", "q?", "--with", "claude:opus", "--with", "copilot:n"])
        with mock.patch.object(advise, "ADVICE_DIR", self.advice), mock.patch("builtins.print"):
            advise.start_ask(first)
            with self.assertRaisesRegex(advise.AdviseError, "repeat those"):
                advise.start_ask(other)

    def test_a_question_starts_with_clean_exclusions_and_refuses_a_wildcard(self):
        panel = ["--with", "claude:opus", "--with", "copilot:m", "--exclude-url"]
        with mock.patch.object(advise, "ADVICE_DIR", self.advice), mock.patch("builtins.print"):
            with self.assertRaisesRegex(advise.AdviseError, "must name one host"):
                advise.start_ask(advise.build_parser().parse_args(["ask", "w?", *panel, "*.example.com"]))
            self.assertFalse((self.advice / advise.question_slug("w?")).exists())
            for _ in range(2):
                args = advise.build_parser().parse_args(["ask", "w?", *panel, "https://example.com/a."])
                self.assertEqual(advise.start_ask(args).excluded, ["https://example.com/a"])



class DeferredFlowTest(AskFlowTest):
    """The frame leaves the predictions out, so they are written after the positions."""

    DEFERRED = True

    def test_predictions_follow_the_positions_and_each_model_estimates_alone(self):
        self.test_every_phase()
        phases = [(item["phase"], item["member"]) for item in self.sessions]
        self.assertEqual(
            [name for name, _ in phases],
            ["frame", *["independent"] * 3, "predictions", *["estimate"] * 3, *["disprove"] * 3,
             *["reply"] * 3, "summary"],
        )  # fmt: skip
        independent = [item for item in self.sessions if item["phase"] == "independent"]
        for item in independent:
            self.assertNotIn("Will thing 0 happen?", item["text"])
        predictions = next(item for item in self.sessions if item["phase"] == "predictions")
        self.assertEqual(phases[4], ("predictions", "p1"))
        for label in ("P1", "P2", "P3"):
            self.assertIn(f"positions/{label}/position.md", predictions["files"])
            self.assertIn(f"positions/{label}/claims.json", predictions["files"])
        for item in (item for item in self.sessions if item["phase"] == "estimate"):
            self.assertEqual(item["files"], ["QUESTION.md", "claims.json", "frame.json", "position.md"])
            self.assertTrue(any(tool in " ".join(item["command"]) for tool in ("web_search", "WebSearch")))
        result = (self.advice / "will-it-rain" / "RESULT.md").read_text()
        self.assertIn("Will thing 0 happen?", result)
        self.assertIn("base 1 of 20 (P1:C2), 0.10 to 0.40", result)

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

    def test_command_output_is_never_committed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            subprocess.run(["git", "-C", temporary, "init", "-q"], check=True)
            subprocess.run(["git", "-C", temporary, "config", "user.name", "t"], check=True)
            subprocess.run(["git", "-C", temporary, "config", "user.email", "t@example.com"], check=True)
            (root / "topic" / "p1").mkdir(parents=True)
            (root / "topic" / "checks.json").write_text("{}")
            (root / "topic" / "command-output.json").write_text('{"C1": "secret"}')
            (root / "topic" / "p1" / "command-output.json").write_text('{"C1": "secret"}')
            advise.commit(root, root / "topic", "Record check")
            listed = subprocess.run(
                ["git", "-C", temporary, "ls-tree", "-r", "--name-only", "HEAD"],
                check=True, capture_output=True, text=True,
            ).stdout.split()  # fmt: skip
            self.assertEqual(listed, ["topic/checks.json"])

    def test_an_ignored_path_commits_only_the_files_already_tracked(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)

            def git(*args):
                return subprocess.run(
                    ["git", "-C", temporary, *args], check=True, capture_output=True, text=True
                ).stdout.split()

            git("init", "-q")
            git("config", "user.name", "t")
            git("config", "user.email", "t@example.com")
            (root / ".gitignore").write_text("topic/\n")
            (root / "topic" / ".logs").mkdir(parents=True)
            (root / "topic" / "RESULT.md").write_text("x")
            git("add", "-f", "topic/RESULT.md")
            git("commit", "-q", "-m", "Track the result")
            (root / "topic" / "RESULT.md").write_text("y")
            (root / "topic" / "sources.txt").write_text("copy")
            (root / "topic" / "command-output.json").write_text("{}")
            (root / "topic" / ".logs" / "a.json").write_text("{}")
            advise.commit(root, root / "topic", "Record result")
            self.assertEqual(git("ls-tree", "-r", "--name-only", "HEAD"), ["topic/RESULT.md"])
            self.assertEqual(git("show", "HEAD:topic/RESULT.md"), ["y"])

    def test_tracked_command_output_and_logs_are_never_committed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)

            def git(*args):
                return subprocess.run(
                    ["git", "-C", temporary, *args], check=True, capture_output=True, text=True
                ).stdout.split()

            git("init", "-q")
            git("config", "user.name", "t")
            git("config", "user.email", "t@example.com")
            (root / ".gitignore").write_text("topic/\n")
            (root / "topic" / ".logs").mkdir(parents=True)
            for name in ("RESULT.md", "command-output.json", ".logs/a.json"):
                (root / "topic" / name).write_text("x")
            git("add", "-f", "topic")
            git("commit", "-q", "-m", "Track everything, as the old hint said")
            for name in ("RESULT.md", "command-output.json", ".logs/a.json"):
                (root / "topic" / name).write_text("y")
            advise.commit(root, root / "topic", "Record result")
            self.assertEqual(git("show", "--name-only", "--format=", "HEAD"), ["topic/RESULT.md"])
            self.assertEqual(git("diff", "--cached", "--name-only"), [])

    def test_an_ignored_path_is_not_committed_and_does_not_fail(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            subprocess.run(["git", "-C", temporary, "init", "-q"], check=True)
            (root / ".gitignore").write_text("topic/\n")
            (root / "topic").mkdir()
            (root / "topic" / "draft.md").write_text("x")
            with mock.patch("builtins.print") as shown:
                advise.commit(root, root / "topic", "Record draft")
            self.assertIn("git ignores", shown.call_args.args[0])
            log = subprocess.run(["git", "-C", temporary, "log"], capture_output=True, text=True, check=False)
            self.assertNotEqual(log.returncode, 0)


class ThirdRunTest(unittest.TestCase):
    """Regression tests from the third run: which settings the collection already enables make a host weaker."""

    PANEL: ClassVar = [advise.Participant("p1", "copilot", "gpt-6.1-terra"), advise.Participant("p2", "claude", "opus")]
    C8: ClassVar = {
        "claim": "P2:C8", "verdict": "unsupported", "check": "Inspect the Set crypto policy block.",
        "because": "The non-FIPS update task also requires the policy file to exist and policy management enabled.",
    }  # fmt: skip
    C8_REPLY: ClassVar = {
        "claim": "P2:C8", "verdict": "correct", "reason": "The disproof names conditions that my claim left out.",
        "corrected": "With default variables the role runs update-crypto-policies --set DEFAULT whenever "
                     "/etc/crypto-policies/config exists and no line in it is exactly that policy name.",
    }  # fmt: skip
    C4: ClassVar = {
        "claim": "P1:C4", "verdict": "unsupported", "because": "The claim is marked Unsourced and has no source.",
        "check": "Compare FUTURE.pol with DEFAULT.pol for min_rsa_size.",
    }  # fmt: skip
    C4_REPLY: ClassVar = {
        "claim": "P1:C4", "verdict": "defend", "reason": "The upstream policy files specify the minimums.",
        "evidence": 'https://gitlab.com/redhat-crypto/fedora-crypto-policies/-/raw/x/policies/FUTURE.pol: '
                    '"min_dh_size = 3072 min_dsa_size = 3072 min_rsa_size = 3072"',
    }  # fmt: skip
    C29: ClassVar = {
        "claim": "P2:C29", "verdict": "disproved", "risk": "The count understates cross-role coordination.",
        "because": "The changelog also describes coordination between chrony and timesyncd in 0.3.0.",
        "instead": "At least two releases, 0.3.0 and 0.7.0, describe coordination between roles.", "evidence": "e",
    }  # fmt: skip
    C29_REPLY: ClassVar = {
        "claim": "P2:C29", "verdict": "correct", "reason": "The disproof is right. The count is 2 of 10.",
        "corrected": "Of the 10 releases after 0.1.0, two added coordination between independently selected roles.",
        "count": {"events": 2, "of": 10},
    }  # fmt: skip
    INITIAL: ClassVar = {
        "p1": {"base_rates": {"F3": {"none_found": "Only the changelog was searched."}}},
        "p2": {"base_rates": {
            "F3": {"events": 0, "of": 10, "rate": 0.0, "claim": "C26"},
            "F9": {"events": 1, "of": 10, "rate": 0.1, "claim": "C29"},
        }},
    }  # fmt: skip

    def build(self, root, p1_replies, p2_replies, command_replies=None):
        challenges = {"p1": [self.C8, self.C29], "p2": [self.C4]}
        checks = {
            "p1": {},
            "p2": {"C26": {"evidence": "quote-found", "command": {"status": "failed", "exit_code": 1}},
                   "C29": {"evidence": "quote-found", "command": {"status": "passed"}}},
        }  # fmt: skip
        for member in self.PANEL:
            (root / member.name).mkdir()
            advise.write_json(root / member.name / "disproof.json", {"challenges": challenges[member.name]})
            advise.write_json(root / member.name / "checks.json", {"results": checks[member.name]})
        return {
            "p1": {"replies": p1_replies, "base_rate_replies": {"F3": {"adopt": "P2:C26"}}},
            "p2": {"replies": p2_replies, "command_replies": command_replies or {}},
        }

    def test_an_unsupported_claim_its_author_corrected_or_defended_with_found_quotes_is_not_open(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            final = self.build(root, [self.C4_REPLY], [self.C8_REPLY, self.C29_REPLY])
            with mock.patch.object(advise, "url_quote_status", return_value="quote-found"):
                found = advise.claim_statuses(root, self.PANEL, final)
            self.assertEqual(found["P2:C8"]["status"], "corrected")
            self.assertEqual(found["P2:C8"]["corrected_text"], self.C8_REPLY["corrected"])
            self.assertEqual(found["P1:C4"]["status"], "defended")
            with mock.patch.object(advise, "url_quote_status", return_value="quote-missing"):
                self.assertEqual(advise.claim_statuses(root, self.PANEL, final)["P1:C4"]["status"], "open")
            final["p1"]["replies"] = [self.C4_REPLY | {"evidence": "my reading"}]
            self.assertEqual(advise.claim_statuses(root, self.PANEL, final)["P1:C4"]["status"], "open")

    def test_a_corrected_base_rate_claim_shows_the_corrected_count(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            final = self.build(root, [], [self.C8_REPLY, self.C29_REPLY], {"C26": {"explained": "Grep exits 1."}})
            status = advise.claim_statuses(root, self.PANEL, final)
            text = advise.base_rate_text(self.PANEL[1], "F9", self.INITIAL, final, status)
            self.assertEqual(text, "2 of 10 (P2:C29, corrected from 1 of 10)")
        claims = {"P2": {"C29"}}
        without = {"replies": [{k: v for k, v in self.C29_REPLY.items() if k != "count"}]}
        with self.assertRaises(advise.AdviseError):
            advise.validate_replies(without, {"P2:C29"}, claims, "p2", {"P2:C29"})
        found = advise.validate_replies({"replies": [self.C29_REPLY]}, {"P2:C29"}, claims, "p2", {"P2:C29"})
        self.assertEqual(found[0]["count"], {"events": 2, "of": 10})
        with self.assertRaises(advise.AdviseError):
            advise.validate_replies(
                {"replies": [self.C29_REPLY | {"count": {"events": 11, "of": 10}}]}, {"P2:C29"}, claims, "p2"
            )

    def test_a_base_rate_whose_command_failed_is_blocked_until_explained(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            final = self.build(root, [], [self.C8_REPLY, self.C29_REPLY])
            commands = advise.failed_commands(root, self.PANEL, final, self.INITIAL)
            self.assertEqual(commands, {"P2:C26": None})
            status = advise.claim_statuses(root, self.PANEL, final)
            own = advise.base_rate_text(self.PANEL[1], "F3", self.INITIAL, final, status, commands)
            self.assertEqual(own, "blocked: the command of P2:C26 failed and was not explained")
            adopted = advise.base_rate_text(self.PANEL[0], "F3", self.INITIAL, final, status, commands)
            self.assertIn("blocked", adopted)
            final["p2"]["command_replies"] = {"C26": {"explained": "grep exits 1 when a release names none."}}
            commands = advise.failed_commands(root, self.PANEL, final, self.INITIAL)
            own = advise.base_rate_text(self.PANEL[1], "F3", self.INITIAL, final, status, commands)
            self.assertEqual(own, "0 of 10 (P2:C26, command failed, explained)")
        self.assertEqual(
            advise.validate_command_replies({"command_replies": {"C26": {"blocked": "Cannot fix."}}}, {"C26"}, "p2"),
            {"C26": {"blocked": "Cannot fix."}},
        )
        for bad in ({}, {"C26": {"explained": ""}}, {"C26": {"fixed": "x"}}, {"C26": "x"}):
            with self.subTest(bad=bad), self.assertRaises(advise.AdviseError):
                advise.validate_command_replies({"command_replies": bad}, {"C26"}, "p2")

    def test_the_frame_may_skip_the_forecast_when_the_reader_controls_the_outcome(self):
        frame = {"sub_questions": ["a?", "b?", "c?"], "forecast_skipped": "The reader maintains the repository."}
        found = advise.validate_frame(frame, True)
        self.assertEqual((found["forecast_skipped"], found["predictions"]), (frame["forecast_skipped"], []))
        self.assertIn("Forecast: skipped", advise.format_frame(found))
        for bad in (frame | {"predictions_deferred": "x"}, frame | {"forecast_skipped": 1}):
            with self.subTest(bad=bad), self.assertRaises(advise.AdviseError):
                advise.validate_frame(bad, True)
        with self.assertRaises(advise.AdviseError):
            advise.validate_frame(frame, False)

    def test_an_excluded_address_is_denied_and_a_reply_citing_it_refused(self):
        excluded = ["https://github.com/konstruktoid/ansible-collection-hardening/pull/160"]
        with self.assertRaises(advise.AdviseError):
            advise.refuse_excluded(
                '{"source": "https://www.github.com/konstruktoid/ansible-collection-hardening/pull/160/files"}',
                excluded, "p2",
            )
        advise.refuse_excluded("https://github.com/konstruktoid/ansible-collection-hardening/pull/16", excluded, "p2")
        advise.refuse_excluded("https://docs.kernel.org/admin-guide/", excluded, "p2")
        repository = ["https://github.com/konstruktoid/ansible-collection-hardening"]
        advise.refuse_excluded("https://github.com/konstruktoid/ansible-collection-hardening-docs/x", repository, "p2")
        for url in ("https://example.com.au/x", "https://example.community/"):
            advise.refuse_excluded(url, ["example.com"], "p2")
        for url in (
            "https://example.com", "https://www.example.com/a?b=1", "https://github.com/o/r?tab=1",
            "see https://github.com/o/r.", "https://github.com/o/r, and", "https://GitHub.com:443/o/r/b",
            "x https://github.com/o/r\\nnext", "https://u@github.com/o/r", "`https://github.com/o/r`",
            "**https://github.com/o/r**", "_https://github.com/o/r_", "|https://github.com/o/r|",
            "{https://github.com/o/r}", "https://github.com/o/r…", "`https://example.com`", "**https://example.com**",
            "https://github.com//o/r", "https://github.com/o/%72", "https://github.com./o/r",
            "https://github.com/x/../o/r", "HTTPS://github.com/o/r",
        ):  # fmt: skip
            with self.subTest(url=url), self.assertRaises(advise.AdviseError):
                advise.refuse_excluded(url, ["example.com", "https://github.com/o/r/"], "p2")
        for name in ("o/r2", "o/r-docs", "o/r.git", "o", "o/r++", "o/r%23", "o/r_(x)", "o/r,_x", "o/r&d"):
            url = f"https://github.com/{name}"
            with self.subTest(url=url):
                advise.refuse_excluded(url, ["https://github.com/o/r"], "p2")
        topic = ["https://forum.example/view?t=5"]
        for url in ("https://forum.example/view?t=52", "https://forum.example/view?t=6", "https://forum.example/view"):
            with self.subTest(url=url):
                advise.refuse_excluded(url, topic, "p2")
        for url in (
            "https://forum.example/view?t=5&p=2", "`https://forum.example/view?t=5#p9`",
            "https://forum.example/view?p=2&t=5", "https://forum.example/view?p=2&amp;t=5.",
        ):  # fmt: skip
            with self.subTest(url=url), self.assertRaises(advise.AdviseError):
                advise.refuse_excluded(url, topic, "p2")
        for prefix, url in (
            ("https://example.com/a?utm_source=x&gclid=1", "https://example.com/a"),
            ("https://example.com/a?utm_source=x&t=5", "https://example.com/a?t=5"),
            ("https://example.com/w/C_(x)", "https://example.com/w/C_(x)"),
            ("https://example.com/w/C_(x)", "https://example.com/w/C_%28x%29"),
        ):
            with self.subTest(prefix=prefix, url=url), self.assertRaises(advise.AdviseError):
                advise.refuse_excluded(url, [prefix], "p2")
        copilot = advise.panel_command(self.PANEL[0], "p", True, None, 1, excluded)
        self.assertIn(f"--deny-url={excluded[0]}", copilot)
        offline = advise.panel_command(self.PANEL[0], "p", False, None, 1, excluded)
        self.assertNotIn(f"--deny-url={excluded[0]}", offline)

    def test_an_apostrophe_inside_an_address_is_part_of_it(self):
        book, quoted = "https://example.com/O'Reilly", "https://example.com/a"
        for prefix, url in (
            (book, book), (book, "https://example.com/O%27Reilly/b"), (book, f"'{book}'"),
            (quoted, f"'{quoted}'"), (quoted, f"['https://example.com/b','{quoted}']"), (quoted, f"{quoted}'s table"),
            ("https://example.com/v?q=O'Reilly", "https://example.com/v?q=O'Reilly&p=2"),
            (book, r"curl https://example.com/O\'Reilly/b"), (book, r"curl 'https://example.com/O'\''Reilly/b'"),
            (book, """curl 'https://example.com/O'"'"'Reilly/b'"""),
            (quoted, f"'https://example.org/b'{quoted}"),
            (book, "https://example.com/O'%52eilly/b"), ("https://example.com/O'%52eilly", f"{book}/b"),
            ("https://example.com/v?next='https://example.org/a", "https://example.com/v?next='https://example.org/a"),
            ("https://example.com/v?next='HTTPS://example.org/a", "https://example.com/v?next='HTTPS://example.org/a"),
        ):  # fmt: skip
            for text in (url, json.dumps({"check": url})):
                with self.subTest(prefix=prefix, text=text), self.assertRaises(advise.AdviseError):
                    advise.refuse_excluded(text, [prefix], "p2")
        for prefix, url in (
            (book, "https://example.com/o/other"), (book, "https://example.com/O'Brien"),
            ("https://example.com/'x", "https://example.com/unrelated"),
        ):
            with self.subTest(prefix=prefix, url=url):
                advise.refuse_excluded(url, [prefix], "p2")

    def test_an_excluded_address_on_its_own_line_is_refused(self):
        excluded = "https://example.com/a"
        for between in ("\n", "\r\n", "\t", " \\\n"):
            text = f"https://example.org/b{between}{excluded}"
            for reply in (text, json.dumps({"check": text})):
                with self.subTest(reply=reply), self.assertRaises(advise.AdviseError):
                    advise.refuse_excluded(reply, [excluded], "p2")
        advise.refuse_excluded(json.dumps({"check": "https://example.org/b\nhttps://example.com/c"}), [excluded], "p2")

    def test_an_exclusion_names_one_host(self):
        self.assertEqual(
            advise.exclusions(["https://example.com/a.", "https://example.com/a?", " example.com:443 "]),
            ["https://example.com/a", "https://example.com/a", "example.com:443"],
        )
        for bad in ("*.example.com", "https://www.*.com/a", "https://[2001:db8::1]/", "https://", "", "{host}/a"):
            with self.subTest(bad=bad), self.assertRaises(advise.AdviseError):
                advise.exclusions([bad])
        for url in ("https://{host}/a", "https://*.foo.org/a", "https://[2001:db8::2]/a"):
            advise.refuse_excluded(url, ["https://[2001:db8::1]/", "*.example.com"], "p2")


if __name__ == "__main__":
    unittest.main()
