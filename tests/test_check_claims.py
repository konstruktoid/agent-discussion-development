"""Tests for the evidence checks."""

import hashlib
import json
import shutil
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import check_claims as cc


def claim(**changes):
    base = {
        "id": "C1",
        "text": "A claim.",
        "confidence": "Certain",
        "load_bearing": True,
        "source": {
            "type": "file",
            "location": "notes.txt",
            "date": "2026-12-19",
            "quote": "the words that are in the source",
        },
    }
    return base | changes


class QuoteTest(unittest.TestCase):
    def test_typography_case_and_line_breaks_do_not_matter(self):
        text = "It says \u201cthe words\nthat  are in\u201d the source \u2014 here."
        self.assertEqual(
            cc.quote_status('"The words that are in" the source - here', text),
            "quote-found",
        )

    def test_pdf_hyphenation_is_joined(self):
        text = "a controlled compar-\nison of two reviewers"
        self.assertEqual(
            cc.quote_status("controlled comparison of two reviewers", text),
            "quote-found",
        )

    def test_changed_figure_is_missing(self):
        text = "only 9.6% of them lead the second model to the same errors"
        self.assertEqual(
            cc.quote_status("only 6.9% of them lead the second model", text),
            "quote-missing",
        )

    def test_bare_figure_is_too_short(self):
        self.assertEqual(
            cc.quote_status("9.6%", "only 9.6% of them"), "quote-too-short"
        )

    def test_hidden_html_is_not_source_text(self):
        text = cc.html_to_text("<p>one <b>tw</b>o</p><script>three</script><p>four</p>")
        self.assertEqual(text.split(), ["one", "two", "four"])


class ValidationTest(unittest.TestCase):
    def load(self, *claims):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "claims.json"
            path.write_text(json.dumps({"claims": claims}))
            return cc.load_claims(path)

    def test_valid_claim(self):
        self.assertEqual(len(self.load(claim())), 1)

    def test_invalid_claims(self):
        for bad in (
            claim(id="../x"),
            claim(confidence="Sure"),
            claim(load_bearing="yes"),
            claim(source=None),
            claim(check={"argv": "rm -rf /"}),
            claim(check={"argv": []}),
            claim(check={"argv": ["true"], "expect": None}),
        ):
            with self.subTest(bad=bad), self.assertRaises(cc.ClaimError):
                self.load(bad)

    def test_a_check_must_say_what_it_expects(self):
        with self.assertRaisesRegex(cc.ClaimError, "C1 check needs expect"):
            self.load(claim(check={"argv": ["true"]}))
        self.assertEqual(len(self.load(claim(check={"argv": ["true"], "expect": ""}))), 1)

    def test_duplicate_id(self):
        with self.assertRaises(cc.ClaimError):
            self.load(claim(), claim())

    def test_missing_program_is_named(self):
        claims = [
            claim(id="C1", check={"argv": ["rg", "x"]}),
            claim(id="C2", check={"argv": ["grep", "x"]}),
            claim(id="C3", check={"argv": ["/opt/tool"]}),
            claim(id="C4"),
        ]
        with mock.patch.object(cc.shutil, "which", side_effect=lambda name, path: None if name == "rg" else name):
            self.assertEqual(cc.missing_programs(claims, sandboxed=True), ["C1 runs rg"])

    def test_sandbox_searches_only_its_own_path(self):
        with mock.patch.object(cc.shutil, "which", return_value="/usr/bin/grep") as which:
            cc.missing_programs([claim(check={"argv": ["grep"]})], sandboxed=True)
        which.assert_called_once_with("grep", path=cc.SANDBOX_PATH)


class SourceTest(unittest.TestCase):
    def resolve(self, address):
        entry = (socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))
        return mock.patch("socket.getaddrinfo", return_value=[entry])

    def test_an_invalid_host_name_is_an_unreadable_source(self):
        for url in ("https://a..example.com/x", "https://" + "a" * 70 + ".com/x"):
            with self.subTest(url=url), self.assertRaises(cc.SourceError):
                cc.validate_url(url)

    def test_a_retry_after_that_is_not_a_finite_number_is_ignored(self):
        for header in ("nan", "inf", "-inf"):
            with self.subTest(header=header):
                self.assertEqual(cc.retry_wait(header, 0), 5.0)

    def test_only_https_without_credentials(self):
        for url in (
            "http://example.com/",
            "file:///etc/passwd",
            "https://user:pw@example.com/",
            "https://example.com:bad/",
        ):
            with self.subTest(url=url), self.assertRaises(cc.SourceError):
                cc.validate_url(url)

    def test_private_addresses_are_refused(self):
        for address in ("127.0.0.1", "10.0.0.1", "169.254.169.254"):
            with self.subTest(address=address), self.resolve(address):
                with self.assertRaises(cc.SourceError):
                    cc.validate_url("https://example.com/")

    def test_redirects_are_checked(self):
        with self.resolve("127.0.0.1"), self.assertRaises(cc.SourceError):
            cc._CheckedRedirects().redirect_request(
                None, None, 302, "", {}, "https://example.com/"
            )

    def test_file_stays_inside_context(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "context"
            root.mkdir()
            (Path(temporary) / "secret").write_text("x")
            (root / "link").symlink_to(Path(temporary) / "secret")
            for location in ("../secret", "/etc/hostname", "link"):
                with self.subTest(location=location), self.assertRaises(cc.SourceError):
                    cc.read_file_source(location, root)

    def test_unparseable_url_is_a_source_error(self):
        with self.assertRaises(cc.SourceError):
            cc.validate_url("https://[::1")

    def test_valid_url_returns_the_checked_address(self):
        with self.resolve("93.184.216.34"):
            self.assertEqual(cc.validate_url("https://example.com/"), "93.184.216.34")

    def test_connection_is_pinned_to_the_checked_address(self):
        context = mock.Mock()
        connection = cc._PinnedHTTPSConnection("example.com", 443, timeout=5, context=context)
        sock = mock.Mock()
        with (
            self.resolve("93.184.216.34"),
            mock.patch("socket.create_connection", return_value=sock) as connect,
        ):
            connection.connect()
        connect.assert_called_once_with(("93.184.216.34", 443), 5, None)
        context.wrap_socket.assert_called_once_with(sock, server_hostname="example.com")

    def test_connection_refuses_a_private_address(self):
        connection = cc._PinnedHTTPSConnection("example.com", 443, context=mock.Mock())
        with (
            self.resolve("10.0.0.1"),
            mock.patch("socket.create_connection") as connect,
            self.assertRaises(cc.SourceError),
        ):
            connection.connect()
        connect.assert_not_called()

    def test_a_direct_connection_never_goes_unpinned_behind_a_proxy_setting(self):
        connection = cc._PinnedHTTPSConnection("example.com", 443, context=mock.Mock())
        with (
            mock.patch("socket.getaddrinfo", side_effect=OSError("no name")),
            mock.patch("urllib.request.getproxies", return_value={"https": "http://proxy:3128"}),
            mock.patch("http.client.HTTPSConnection.connect") as unpinned,
            mock.patch("socket.create_connection") as connect,
            self.assertRaises(cc.SourceError),
        ):
            connection.connect()
        unpinned.assert_not_called()
        connect.assert_not_called()

    def test_fetch_uses_the_pinned_handler(self):
        with mock.patch("urllib.request.build_opener") as build, self.resolve("93.184.216.34"):
            build.return_value.open.side_effect = OSError("stop")
            with self.assertRaises(cc.SourceError):
                cc.fetch_url("https://example.com/")
        self.assertIn(cc._PinnedHTTPSHandler, build.call_args.args)

    def test_a_rate_limited_fetch_is_retried_after_the_wait_the_server_asks_for(self):
        import email.message
        import urllib.error

        def limited(after):
            headers = email.message.Message()
            if after is not None:
                headers["Retry-After"] = after
            return urllib.error.HTTPError("https://example.com/", 429, "Too Many Requests", headers, None)

        page = mock.MagicMock()
        page.__enter__.return_value.read.return_value = b"the text"
        page.__enter__.return_value.headers.get_content_type.return_value = "text/plain"
        page.__enter__.return_value.headers.get_content_charset.return_value = "utf-8"
        with (
            mock.patch("urllib.request.build_opener") as build,
            mock.patch("time.sleep") as sleep,
            mock.patch.object(cc, "pace"),
            self.resolve("93.184.216.34"),
        ):
            build.return_value.open.side_effect = [limited("2"), limited(None), page]
            self.assertEqual(cc.fetch_url("https://example.com/"), "the text")
            self.assertEqual([c.args[0] for c in sleep.call_args_list], [2.0, 10.0])
            build.return_value.open.side_effect = [limited("600")] * cc.FETCH_ATTEMPTS
            with self.assertRaises(cc.SourceError):
                cc.fetch_url("https://example.com/")
            self.assertEqual(sleep.call_args_list[-1].args[0], cc.MAX_RETRY_WAIT)
            build.return_value.open.side_effect = urllib.error.HTTPError("u", 404, "Not Found", None, None)
            sleep.reset_mock()
            with self.assertRaises(cc.SourceError):
                cc.fetch_url("https://example.com/")
            sleep.assert_not_called()

    def test_a_charset_that_cannot_decode_the_page_falls_back_to_utf_8(self):
        page = mock.MagicMock()
        response = page.__enter__.return_value
        response.read.return_value = "the text \u2014 here".encode() + b" \xff"
        response.headers.get_content_type.return_value = "text/plain"
        with (
            mock.patch("urllib.request.build_opener") as build,
            mock.patch.object(cc, "pace"),
            self.resolve("93.184.216.34"),
        ):
            build.return_value.open.return_value = page
            for charset in ("idna", "undefined", "hex", "no-such-charset"):
                response.headers.get_content_charset.return_value = charset
                with self.subTest(charset=charset):
                    self.assertEqual(cc.fetch_url("https://example.com/"), "the text \u2014 here \ufffd")

    def test_requests_to_one_host_are_spaced_and_other_hosts_are_not_held_up(self):
        clock = [100.0]
        with (
            mock.patch.dict(cc._LAST_FETCH, clear=True),
            mock.patch("time.monotonic", side_effect=lambda: clock[0]),
            mock.patch("time.sleep", side_effect=lambda seconds: clock.__setitem__(0, clock[0] + seconds)) as sleep,
        ):
            cc.pace("raw.githubusercontent.com")
            cc.pace("docs.kernel.org")
            clock[0] += 0.5
            cc.pace("raw.githubusercontent.com")
            self.assertEqual([c.args[0] for c in sleep.call_args_list], [cc.HOST_SPACING - 0.5])
            clock[0] += 10
            cc.pace("raw.githubusercontent.com")
            self.assertEqual(sleep.call_count, 1)

    def test_a_cut_off_response_is_a_source_error(self):
        import http.client

        for error in (http.client.IncompleteRead(b"te", 2), http.client.RemoteDisconnected("closed")):
            with (
                self.subTest(error=type(error).__name__),
                mock.patch("urllib.request.build_opener") as build,
                self.resolve("93.184.216.34"),
            ):
                build.return_value.open.return_value.__enter__.return_value.read.side_effect = error
                with self.assertRaises(cc.SourceError):
                    cc.fetch_url("https://example.com/")

    def test_unreadable_paths_are_source_errors(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "loop").symlink_to(root / "loop")
            for location in ("loop", "bad\0name"):
                with self.subTest(location=location), self.assertRaises(cc.SourceError):
                    cc.read_file_source(location, root)

    def test_pdf_file_goes_through_pdf_extraction(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "a.pdf").write_bytes(b"%PDF-1.7 binary")
            (root / "a.txt").write_text("plain text")
            with mock.patch.object(cc, "_pdf_to_text", return_value="from pdf") as convert:
                self.assertEqual(cc.read_file_source("a.pdf", root), "from pdf")
                self.assertEqual(cc.read_file_source("a.txt", root), "plain text")
            convert.assert_called_once_with(b"%PDF-1.7 binary")


class CheckTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.topic = Path(temporary.name) / "topic"
        self.context = Path(temporary.name) / "context"
        self.topic.mkdir()
        self.context.mkdir()
        (self.context / "notes.txt").write_text("See the words that are in the source.")
        patch = mock.patch.object(cc, "sandbox_available", return_value=False)
        patch.start()
        self.addCleanup(patch.stop)

    def check(self, *claims, approve=False):
        (self.topic / "claims.json").write_text(json.dumps({"claims": claims}))
        return cc.check_claims(self.topic, self.context, lambda *_: approve)

    def test_source_is_saved_and_quote_found(self):
        result = self.check(claim())["results"]["C1"]
        self.assertEqual(result["evidence"], "quote-found")
        self.assertIn("the words", (self.topic / result["saved_as"]).read_text())

    def test_command_needs_approval(self):
        marker = self.context / "ran"
        item = claim(check={"argv": ["touch", str(marker)], "expect": ""})
        self.assertEqual(
            self.check(item)["results"]["C1"]["command"]["status"], "not-run"
        )
        self.assertFalse(marker.exists())
        self.check(item, approve=True)
        self.assertTrue(marker.exists())

    def test_command_result(self):
        for code, expect, status in (
            ("print('yes')", "yes", "passed"),
            ("print('yes')", "no", "failed"),
            ("raise SystemExit(1)", "", "failed"),
        ):
            item = claim(check={"argv": [sys.executable, "-c", code], "expect": expect})
            with self.subTest(code=code, expect=expect):
                report = self.check(item, approve=True)
                self.assertEqual(report["results"]["C1"]["command"]["status"], status)

    def test_command_output_goes_to_a_separate_file_not_checks_json(self):
        item = claim(check={"argv": [sys.executable, "-c", "print('kernel 7.0')"], "expect": "kernel"})
        report = self.check(item, approve=True)
        self.assertNotIn("output", report["results"]["C1"]["command"])
        self.assertNotIn("kernel 7.0", (self.topic / "checks.json").read_text())
        written = json.loads((self.topic / cc.COMMAND_OUTPUT).read_text())
        self.assertIn("kernel 7.0", written["C1"])
        self.check(claim())
        self.assertFalse((self.topic / cc.COMMAND_OUTPUT).exists())

    def test_argv_does_not_reach_a_shell(self):
        item = claim(check={"argv": ["echo", "$(id)"], "expect": "$(id)"})
        report = self.check(item, approve=True)
        self.assertEqual(report["results"]["C1"]["command"]["status"], "passed")

    def test_digest_is_of_the_validated_bytes(self):
        claims_file = self.topic / "claims.json"
        claims_file.write_text(json.dumps({"claims": [claim(check={"argv": ["true"], "expect": ""})]}))
        validated = claims_file.read_bytes()

        def edit_during_prompt(*_):
            claims_file.write_text(json.dumps({"claims": [claim(text="Edited.")]}))
            return False

        report = cc.check_claims(self.topic, self.context, edit_during_prompt)
        self.assertEqual(report["claims_sha256"], hashlib.sha256(validated).hexdigest())
        self.assertNotEqual(report["claims_sha256"], cc.digest(claims_file))

    def test_digest_matches_digest_function_for_unchanged_file(self):
        report = self.check(claim())
        self.assertEqual(report["claims_sha256"], cc.digest(self.topic / "claims.json"))

    def test_problems_are_listed(self):
        source = claim()["source"] | {"quote": "words that are nowhere in it"}
        item = claim(source=source, check={"argv": ["false"], "expect": ""})
        self.assertEqual(
            cc.problems([item], self.check(item)),
            [
                "C1 (load-bearing): quote-missing",
                "C1 (load-bearing): command not-run",
            ],
        )


class SandboxTest(unittest.TestCase):
    def test_the_command_is_wrapped_with_no_network_no_environment_and_a_read_only_context(self):
        wrapped = cc.sandbox_argv(Path("/ctx"), ["cat", "f.txt"])
        self.assertEqual(wrapped[0], "bwrap")
        for flag in ("--unshare-all", "--clearenv", "--die-with-parent", "--new-session"):
            self.assertIn(flag, wrapped)
        self.assertNotIn("--share-net", wrapped)
        self.assertIn(["--ro-bind", "/ctx", "/work"], [wrapped[i : i + 3] for i in range(len(wrapped) - 2)])
        self.assertEqual(wrapped[wrapped.index("--") + 1 :], ["cat", "f.txt"])
        for home in ("/home", "/root", "/run", "/var"):
            self.assertNotIn(home, wrapped)

    def test_a_sandboxed_command_runs_without_asking(self):
        asked = []
        with mock.patch("subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout=b"ok", stderr=b"")
            result = cc.run_check("C1", {"argv": ["cat", "f"], "expect": "ok"}, Path("/ctx"), asked.append, True)
        self.assertEqual(asked, [])
        self.assertEqual((result["status"], result["approval"]), ("passed", "sandbox"))
        self.assertEqual(run.call_args.args[0][0], "bwrap")

    def test_an_unsandboxed_command_still_asks(self):
        asked = []
        with mock.patch("subprocess.run") as run:
            result = cc.run_check("C1", {"argv": ["cat", "f"]}, Path("/ctx"), lambda *a: asked.append(a) or False)
        self.assertEqual(result, {"status": "not-run"})
        self.assertEqual(len(asked), 1)
        run.assert_not_called()

    def test_without_bwrap_the_sandbox_is_unavailable(self):
        cc.sandbox_available.cache_clear()
        self.addCleanup(cc.sandbox_available.cache_clear)
        with mock.patch("shutil.which", return_value=None):
            self.assertFalse(cc.sandbox_available())

    @unittest.skipUnless(shutil.which("bwrap"), "bubblewrap is not installed")
    def test_the_real_sandbox_reads_the_context_and_refuses_writes_the_network_and_secrets(self):
        cc.sandbox_available.cache_clear()
        self.addCleanup(cc.sandbox_available.cache_clear)
        if not cc.sandbox_available():
            self.skipTest("bubblewrap cannot create namespaces here")
        with tempfile.TemporaryDirectory() as temporary:
            context = Path(temporary)
            (context / "f.txt").write_text("hello")

            def run(*argv, **extra):
                return cc.run_check("C1", {"argv": list(argv), "expect": "", **extra}, context, None, True)

            self.assertEqual(run("cat", "f.txt", expect="hello")["status"], "passed")
            self.assertEqual(run("touch", "f.txt")["status"], "failed")
            self.assertEqual(run("touch", "/usr/x")["status"], "failed")
            self.assertEqual(run("ls", "/home")["status"], "failed")
            with mock.patch.dict("os.environ", {"SECRET_TOKEN": "hunter2"}):
                result = run("env")
            self.assertNotIn("hunter2", result["output"])
            python = "/usr/bin/python3"
            if Path(python).exists():
                connect = "import socket; socket.create_connection(('1.1.1.1', 53), 3)"
                self.assertEqual(run(python, "-c", "print('up')", expect="up")["status"], "passed")
                self.assertEqual(run(python, "-c", connect)["status"], "failed")
            self.assertEqual(run("sh", "-c", "cat /proc/self/environ", expect="hunter2")["status"], "failed")


class ShortQuoteTest(unittest.TestCase):
    TEXT = "Rule RHEL-09-212040 requires page_poison=1 and was released 2024-07-17 by DISA."

    def test_a_short_phrase_found_as_whole_words_is_weaker_than_a_quote(self):
        self.assertEqual(cc.quote_status("page_poison=1", self.TEXT), "quote-too-short")
        self.assertEqual(cc.quote_status("page_poison=1", self.TEXT, allow_short=True), "short-quote-found")
        self.assertEqual(cc.quote_status("2024-07-17", self.TEXT, allow_short=True), "short-quote-found")
        self.assertEqual(cc.quote_status("page_poison=2", self.TEXT, allow_short=True), "quote-missing")

    def test_a_short_phrase_inside_a_longer_word_does_not_count(self):
        self.assertEqual(cc.quote_status("poison=1", "page_poison=10 here", allow_short=True), "quote-missing")
        self.assertEqual(cc.quote_status("age_poison", "page_poison=1", allow_short=True), "quote-missing")

    def test_a_bare_figure_stays_too_short_even_when_short_quotes_are_allowed(self):
        self.assertEqual(cc.quote_status("9.6%", "only 9.6% of them", allow_short=True), "quote-too-short")


if __name__ == "__main__":
    unittest.main()
