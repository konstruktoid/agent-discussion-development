"""Check the evidence behind an advisory without asking a model.

Every claim names a source and a verbatim quote, or a command, or both. This
module fetches the source itself, looks for the quote in the fetched text, and
runs a command only after a person has approved that exact command. It does not
decide whether a quote supports its claim. That is the reviewers' job.
"""

from __future__ import annotations

import functools
import hashlib
import html.parser
import http.client
import ipaddress
import json
import math
import re
import shutil
import socket
import ssl
import subprocess
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

CONFIDENCE = ("Certain", "Likely", "Guessing", "Unsourced")
FETCH_TIMEOUT = 30
FETCH_ATTEMPTS = 4
MAX_RETRY_WAIT = 60
RETRY_STATUSES = (429, 503)
HOST_SPACING = 2.0
_LAST_FETCH: dict[str, float] = {}
COMMAND_TIMEOUT = 600
MAX_SOURCE_BYTES = 20_000_000
OUTPUT_TAIL = 2_000
# Written next to checks.json and never committed: a command can print any file it can read.
COMMAND_OUTPUT = "command-output.json"

# A shorter quote, such as a bare figure, matches by accident.
MIN_QUOTE_CHARS = 20
# Evidence in a reply or a disproof may be a short exact phrase, such as a date or a setting, found as whole words.
MIN_SHORT_QUOTE_CHARS = 8

Confirm = Callable[[str, list[str]], bool]

# What a sandboxed command can read; the home directory, /run, /var and the environment are not here.
SANDBOX_READABLE = ("/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/etc", "/sys")
SANDBOX_PATH = "/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"


class ClaimError(ValueError):
    """The claims file does not follow templates/CLAIMS.md."""


class SourceError(RuntimeError):
    """A source could not be read as text."""


def _require_text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ClaimError(f"{label} must be a non-empty string")
    return value


def _validate_claim(claim: Any, seen: set[str]) -> None:
    if not isinstance(claim, dict):
        raise ClaimError("each claim must be an object")
    claim_id = _require_text(claim.get("id"), "claim id")
    if not re.fullmatch(r"C[0-9]{1,3}", claim_id):
        raise ClaimError(f"claim id must look like C1: {claim_id!r}")
    if claim_id in seen:
        raise ClaimError(f"{claim_id} is declared twice")
    seen.add(claim_id)

    _require_text(claim.get("text"), f"{claim_id} text")
    if claim.get("confidence") not in CONFIDENCE:
        raise ClaimError(
            f"{claim_id} confidence must be one of {', '.join(CONFIDENCE)}"
        )
    if not isinstance(claim.get("load_bearing"), bool):
        raise ClaimError(f"{claim_id} load_bearing must be true or false")

    source, check = claim.get("source"), claim.get("check")
    if source is not None:
        if not isinstance(source, dict) or source.get("type") not in ("url", "file"):
            raise ClaimError(f"{claim_id} source type must be url or file")
        for field in ("location", "quote", "date"):
            _require_text(source.get(field), f"{claim_id} source {field}")
    if check is not None:
        argv = check.get("argv") if isinstance(check, dict) else None
        if (
            not isinstance(argv, list)
            or not argv
            or not all(isinstance(a, str) for a in argv)
        ):
            raise ClaimError(
                f"{claim_id} check argv must be a non-empty list of strings"
            )
        if not isinstance(check.get("expect"), str):
            raise ClaimError(
                f'{claim_id} check needs expect: the text its output must contain, or "" if exit status 0 settles it'
            )
    if source is None and check is None and claim["confidence"] != "Unsourced":
        raise ClaimError(
            f"{claim_id} has no source and no check, so it must be Unsourced"
        )


def _read_claims_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except FileNotFoundError as error:
        raise ClaimError(f"{path.name} does not exist") from error


def _parse_claims(raw: bytes, name: str) -> list[dict[str, Any]]:
    try:
        data = json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError as error:
        raise ClaimError(f"{name} is not valid UTF-8: {error}") from error
    except json.JSONDecodeError as error:
        raise ClaimError(f"{name} is not valid JSON: {error}") from error
    claims = data.get("claims") if isinstance(data, dict) else None
    if not isinstance(claims, list) or not claims:
        raise ClaimError(f"{name} must hold a non-empty claims list")
    seen: set[str] = set()
    for claim in claims:
        _validate_claim(claim, seen)
    return claims


def load_claims(path: Path) -> list[dict[str, Any]]:
    """Read and validate a claims file."""
    return _parse_claims(_read_claims_bytes(path), path.name)


def normalise(text: str) -> str:
    """Reduce text to a form in which typography and line breaks do not matter."""
    text = unicodedata.normalize("NFKC", text)
    text = text.translate(
        str.maketrans(
            "\u2018\u2019\u201c\u201d\u2010\u2011\u2013\u2014\u2212", "''\"\"-----"
        )
    )
    text = text.replace("\u00ad", "")
    return re.sub(r"\s+", " ", text).strip().casefold()


def quote_status(quote: str, text: str, allow_short: bool = False) -> str:
    """Say whether the quote appears in the source text.

    A quote too short to tie a source to a claim is refused, unless allow_short is set: then it must appear
    as whole words, and the weaker result is short-quote-found.
    """
    wanted = normalise(quote)
    if len(wanted) < MIN_QUOTE_CHARS:
        if not allow_short or len(wanted) < MIN_SHORT_QUOTE_CHARS:
            return "quote-too-short"
        whole = rf"(?<!\w){re.escape(wanted)}(?!\w)"
        return "short-quote-found" if re.search(whole, normalise(text)) else "quote-missing"
    if wanted in normalise(text):
        return "quote-found"
    # A PDF breaks words across lines with a hyphen that is not in the word.
    return (
        "quote-found"
        if wanted in normalise(re.sub(r"-\s*\n\s*", "", text))
        else "quote-missing"
    )


class _TextExtractor(html.parser.HTMLParser):
    """Collect visible text."""

    HIDDEN = frozenset({"script", "style", "noscript", "template"})
    INLINE = frozenset(
        {
            "a",
            "abbr",
            "b",
            "cite",
            "code",
            "em",
            "i",
            "kbd",
            "mark",
            "q",
            "s",
            "small",
            "span",
            "strong",
            "sub",
            "sup",
            "u",
            "var",
        }
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._hidden = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.HIDDEN:
            self._hidden += 1
        elif tag not in self.INLINE:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.HIDDEN:
            self._hidden = max(0, self._hidden - 1)
        elif tag not in self.INLINE:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self.parts.append(data)


def html_to_text(markup: str) -> str:
    """Return the visible text of an HTML document."""
    extractor = _TextExtractor()
    extractor.feed(markup)
    extractor.close()
    return "".join(extractor.parts)


def _resolve_public(host: str, port: int, direct: bool = False) -> str | None:
    """Return the first address of a host after checking that all are public.

    None means a proxy is configured and will resolve the name instead. A direct
    connection never gets None: it must reach an address that was checked.
    """
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except UnicodeError as error:
        raise SourceError(f"{host} is not a valid host name") from error
    except OSError as error:
        # Behind a proxy, the proxy resolves the name and this host may not.
        if not direct and urllib.request.getproxies().get("https"):
            return None
        raise SourceError(f"cannot resolve {host}") from error
    if not found:
        raise SourceError(f"cannot resolve {host}")
    for entry in found:
        if not ipaddress.ip_address(entry[4][0]).is_global:
            raise SourceError(f"{host} resolves to a non-public address")
    return found[0][4][0]


def validate_url(url: str) -> str | None:
    """Refuse anything but HTTPS to a public address and return that address.

    The URL was written by a model that reads the web, so it is untrusted.
    The connection resolves the name again and pins to its own checked address.
    """
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname
        port = parts.port or 443
    except ValueError as error:
        raise SourceError(f"invalid URL: {url}") from error
    if parts.scheme != "https" or not host:
        raise SourceError(f"not an https URL: {url}")
    if parts.username or parts.password:
        raise SourceError("URL carries credentials")
    return _resolve_public(host, port)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Connect to the address that was checked, but verify the certificate for the name."""

    def connect(self) -> None:
        # Only a proxy tunnel may connect unpinned: the proxy, not this host, resolves the name.
        if self._tunnel_host:
            super().connect()
            return
        address = _resolve_public(self.host, self.port, direct=True)
        sock = socket.create_connection(
            (address, self.port), self.timeout, self.source_address
        )
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self) -> None:
        super().__init__(context=ssl.create_default_context())

    def https_open(self, req):
        return self.do_open(_PinnedHTTPSConnection, req, context=self._context)


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _pdf_to_text(body: bytes) -> str:
    if not shutil.which("pdftotext"):
        raise SourceError("pdftotext is not installed, so a PDF cannot be read")
    try:
        done = subprocess.run(
            ["pdftotext", "-", "-"],
            input=body,
            capture_output=True,
            timeout=FETCH_TIMEOUT,
            check=True,
        )
    except subprocess.SubprocessError as error:
        raise SourceError("pdftotext could not read the PDF") from error
    return done.stdout.decode("utf-8", "replace")


def retry_wait(header: str | None, attempt: int) -> float:
    """Seconds to wait before asking a rate-limited server again: its Retry-After, or a doubling wait, capped."""
    try:
        wanted = float(header) if header else 5.0 * 2**attempt
    except ValueError:
        wanted = 5.0 * 2**attempt
    if not math.isfinite(wanted):
        wanted = 5.0 * 2**attempt
    return min(max(wanted, 0.0), MAX_RETRY_WAIT)


def pace(host: str) -> None:
    """Wait until HOST_SPACING seconds have passed since the last request to this host, so a burst is not limited."""
    last = _LAST_FETCH.get(host)
    if last is not None:
        wait = last + HOST_SPACING - time.monotonic()
        if wait > 0:
            time.sleep(wait)
    _LAST_FETCH[host] = time.monotonic()


def fetch_url(url: str) -> str:
    """Download a page or PDF and return its text."""
    validate_url(url)
    opener = urllib.request.build_opener(_CheckedRedirects, _PinnedHTTPSHandler)
    request = urllib.request.Request(
        url, headers={"User-Agent": "agent-discussion-development claim checker"}
    )
    host = (urllib.parse.urlsplit(url).hostname or "").casefold()
    for attempt in range(FETCH_ATTEMPTS):
        pace(host)
        try:
            with opener.open(request, timeout=FETCH_TIMEOUT) as response:
                body = response.read(MAX_SOURCE_BYTES + 1)
                kind = response.headers.get_content_type()
                charset = response.headers.get_content_charset() or "utf-8"
            break
        except urllib.error.HTTPError as error:
            if error.code not in RETRY_STATUSES or attempt == FETCH_ATTEMPTS - 1:
                raise SourceError(f"fetch failed: {error!r}") from error
            time.sleep(retry_wait(error.headers.get("Retry-After") if error.headers else None, attempt))
        except (OSError, ValueError, http.client.HTTPException) as error:
            raise SourceError(f"fetch failed: {error!r}") from error
    if len(body) > MAX_SOURCE_BYTES:
        raise SourceError("source is larger than the size limit")
    if kind == "application/pdf" or body.startswith(b"%PDF-"):
        return _pdf_to_text(body)
    try:
        text = body.decode(charset, "replace")
    except (LookupError, UnicodeError):
        # Some codecs, such as idna, exist but cannot replace what they fail to decode.
        text = body.decode("utf-8", "replace")
    return html_to_text(text) if "html" in kind else text


def read_file_source(location: str, context: Path | None) -> str:
    """Read a source file from inside the context directory."""
    if context is None:
        raise SourceError("a file source needs --context")
    try:
        root = context.resolve()
        path = (root / location).resolve()
        if not path.is_relative_to(root):
            raise SourceError(f"{location} is outside the context directory")
        body = path.read_bytes()
    except SourceError:
        raise
    except (OSError, RuntimeError, ValueError) as error:
        raise SourceError(f"cannot read {location}") from error
    if body.startswith(b"%PDF-"):
        return _pdf_to_text(body)
    return body.decode("utf-8", errors="replace")


def sandbox_argv(cwd: Path, argv: list[str]) -> list[str]:
    """Wrap a command in bubblewrap: read-only files, no network, no host environment, no processes."""
    wrapped = [
        "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
        "--setenv", "PATH", SANDBOX_PATH,
        "--setenv", "HOME", "/tmp", "--setenv", "LANG", "C.UTF-8",
    ]  # fmt: skip
    for root in SANDBOX_READABLE:
        wrapped += ["--ro-bind-try", root, root]
    wrapped += [
        "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
        "--ro-bind", str(cwd), "/work", "--chdir", "/work", "--", *argv,
    ]  # fmt: skip
    return wrapped


@functools.cache
def sandbox_available() -> bool:
    """Whether bubblewrap runs here, which an unprivileged-namespace restriction can prevent."""
    if not shutil.which("bwrap"):
        return False
    with tempfile.TemporaryDirectory(prefix="claim-sandbox-") as scratch:
        try:
            done = subprocess.run(
                sandbox_argv(Path(scratch), ["true"]), capture_output=True, timeout=30, check=False
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
    return done.returncode == 0


def missing_programs(claims: list[dict[str, Any]], sandboxed: bool) -> list[str]:
    """Name each claim whose command runs a program that is not installed where commands run."""
    # Shell functions and aliases are not programs, and the sandbox sees only the system directories.
    path = SANDBOX_PATH if sandboxed else None
    missing = []
    for claim in claims:
        program = (claim.get("check") or {}).get("argv", [""])[0]
        if program and "/" not in program and shutil.which(program, path=path) is None:
            missing.append(f"{claim['id']} runs {program}")
    return missing


def run_check(
    claim_id: str, check: dict[str, Any], cwd: Path, confirm: Confirm, sandboxed: bool = False
) -> dict[str, Any]:
    """Run one command, without a shell: in a sandbox without asking, otherwise if a person approves it."""
    argv = check["argv"]
    if not sandboxed and not confirm(claim_id, argv):
        return {"status": "not-run"}
    approval = "sandbox" if sandboxed else "person"
    try:
        done = subprocess.run(
            sandbox_argv(cwd, argv) if sandboxed else argv,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=COMMAND_TIMEOUT,
            check=False,
        )
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        return {"status": "failed", "approval": approval, "output": str(error)[-OUTPUT_TAIL:]}
    output = (done.stdout + done.stderr).decode("utf-8", "replace")
    passed = done.returncode == 0 and check["expect"] in output
    return {
        "status": "passed" if passed else "failed",
        "approval": approval,
        "exit_code": done.returncode,
        "output": output[-OUTPUT_TAIL:],
    }


def digest(path: Path) -> str:
    """Return the SHA-256 of a file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_claims(
    topic_dir: Path, context: Path | None, confirm: Confirm
) -> dict[str, Any]:
    """Check every claim, save the sources, and write checks.json."""
    claims_file = topic_dir / "claims.json"
    raw = _read_claims_bytes(claims_file)
    claims = _parse_claims(raw, claims_file.name)
    sources = topic_dir / "sources"
    if sources.exists():
        shutil.rmtree(sources)
    sources.mkdir()

    texts: dict[tuple[str, str], str | SourceError] = {}
    results: dict[str, Any] = {}
    outputs: dict[str, str] = {}
    for claim in claims:
        result: dict[str, Any] = {
            "evidence": "unsourced",
            "command": {"status": "none"},
        }
        if source := claim.get("source"):
            key = (source["type"], source["location"])
            if key not in texts:
                try:
                    texts[key] = (
                        fetch_url(key[1])
                        if key[0] == "url"
                        else read_file_source(key[1], context)
                    )
                except SourceError as error:
                    texts[key] = error
            text = texts[key]
            if isinstance(text, SourceError):
                result |= {"evidence": "source-unreadable", "detail": str(text)}
            else:
                name = hashlib.sha256("\0".join(key).encode()).hexdigest()[:12] + ".txt"
                (sources / name).write_text(text, encoding="utf-8")
                result |= {
                    "evidence": quote_status(source["quote"], text),
                    "saved_as": f"sources/{name}",
                }
        if check := claim.get("check"):
            with tempfile.TemporaryDirectory(prefix="claim-check-") as scratch:
                result["command"] = run_check(
                    claim["id"], check, context or Path(scratch), confirm, sandbox_available()
                )
            # Command output can hold anything the command could read, so it stays out of checks.json.
            if output := result["command"].pop("output", None):
                outputs[claim["id"]] = output
        results[claim["id"]] = result

    output_file = topic_dir / COMMAND_OUTPUT
    output_file.unlink(missing_ok=True)
    if outputs:
        output_file.write_text(json.dumps(outputs, indent=2) + "\n", encoding="utf-8")

    report = {"claims_sha256": hashlib.sha256(raw).hexdigest(), "results": results}
    (topic_dir / "checks.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    return report


def problems(claims: list[dict[str, Any]], report: dict[str, Any]) -> list[str]:
    """List every claim whose evidence or command did not hold."""
    found = []
    for claim in claims:
        weight = "load-bearing" if claim["load_bearing"] else "supporting"
        result = report["results"].get(claim["id"])
        if result is None:
            found.append(f"{claim['id']} ({weight}): not checked, added after the check")
            continue
        if claim.get("source") and result["evidence"] != "quote-found":
            found.append(f"{claim['id']} ({weight}): {result['evidence']}")
        if result["command"]["status"] in ("failed", "not-run"):
            found.append(
                f"{claim['id']} ({weight}): command {result['command']['status']}"
            )
    return found
