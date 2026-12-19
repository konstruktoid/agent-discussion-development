"""Check the evidence behind an advisory without asking a model.

Every claim names a source and a verbatim quote, or a command, or both. This
module fetches the source itself, looks for the quote in the fetched text, and
runs a command only after a person has approved that exact command. It does not
decide whether a quote supports its claim. That is the reviewers' job.
"""

from __future__ import annotations

import hashlib
import html.parser
import ipaddress
import json
import re
import shutil
import socket
import subprocess
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

CONFIDENCE = ("Certain", "Likely", "Guessing", "Unsourced")
FETCH_TIMEOUT = 30
COMMAND_TIMEOUT = 600
MAX_SOURCE_BYTES = 20_000_000
OUTPUT_TAIL = 2_000

# A shorter quote, such as a bare figure, matches by accident.
MIN_QUOTE_CHARS = 20

Confirm = Callable[[str, list[str]], bool]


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
        if not isinstance(check.get("expect", ""), str):
            raise ClaimError(f"{claim_id} check expect must be a string")
    if source is None and check is None and claim["confidence"] != "Unsourced":
        raise ClaimError(
            f"{claim_id} has no source and no check, so it must be Unsourced"
        )


def load_claims(path: Path) -> list[dict[str, Any]]:
    """Read and validate a claims file."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise ClaimError(f"{path.name} does not exist") from error
    except json.JSONDecodeError as error:
        raise ClaimError(f"{path.name} is not valid JSON: {error}") from error
    claims = data.get("claims") if isinstance(data, dict) else None
    if not isinstance(claims, list) or not claims:
        raise ClaimError(f"{path.name} must hold a non-empty claims list")
    seen: set[str] = set()
    for claim in claims:
        _validate_claim(claim, seen)
    return claims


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


def quote_status(quote: str, text: str) -> str:
    """Say whether the quote appears in the source text."""
    wanted = normalise(quote)
    if len(wanted) < MIN_QUOTE_CHARS:
        return "quote-too-short"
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


def validate_url(url: str) -> None:
    """Refuse anything but HTTPS to a public address.

    The URL was written by a model that reads the web, so it is untrusted. The
    address can change between this lookup and the connection, so this limits
    accidents and simple attacks. It is not a network boundary.
    """
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise SourceError(f"not an https URL: {url}")
    if parts.username or parts.password:
        raise SourceError("URL carries credentials")
    try:
        port = parts.port or 443
        found = socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
    except ValueError as error:
        raise SourceError(f"invalid URL: {url}") from error
    except OSError as error:
        # Behind a proxy, the proxy resolves the name and this host may not.
        if urllib.request.getproxies().get("https"):
            return
        raise SourceError(f"cannot resolve {parts.hostname}") from error
    for entry in found:
        if not ipaddress.ip_address(entry[4][0]).is_global:
            raise SourceError(f"{parts.hostname} resolves to a non-public address")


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


def fetch_url(url: str) -> str:
    """Download a page or PDF and return its text."""
    validate_url(url)
    opener = urllib.request.build_opener(_CheckedRedirects)
    request = urllib.request.Request(
        url, headers={"User-Agent": "agent-discussion-development claim checker"}
    )
    try:
        with opener.open(request, timeout=FETCH_TIMEOUT) as response:
            body = response.read(MAX_SOURCE_BYTES + 1)
            kind = response.headers.get_content_type()
            charset = response.headers.get_content_charset() or "utf-8"
    except (OSError, ValueError) as error:
        raise SourceError(f"fetch failed: {error}") from error
    if len(body) > MAX_SOURCE_BYTES:
        raise SourceError("source is larger than the size limit")
    if kind == "application/pdf" or body.startswith(b"%PDF-"):
        return _pdf_to_text(body)
    try:
        text = body.decode(charset, "replace")
    except LookupError:
        text = body.decode("utf-8", "replace")
    return html_to_text(text) if "html" in kind else text


def read_file_source(location: str, context: Path | None) -> str:
    """Read a source file from inside the context directory."""
    if context is None:
        raise SourceError("a file source needs --context")
    root = context.resolve()
    path = (root / location).resolve()
    if not path.is_relative_to(root):
        raise SourceError(f"{location} is outside the context directory")
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        raise SourceError(f"cannot read {location}") from error


def run_check(
    claim_id: str, check: dict[str, Any], cwd: Path, confirm: Confirm
) -> dict[str, Any]:
    """Run one command, without a shell, if a person approves it."""
    argv = check["argv"]
    if not confirm(claim_id, argv):
        return {"status": "not-run"}
    try:
        done = subprocess.run(
            argv,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=COMMAND_TIMEOUT,
            check=False,
        )
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        return {"status": "failed", "output": str(error)[-OUTPUT_TAIL:]}
    output = (done.stdout + done.stderr).decode("utf-8", "replace")
    passed = done.returncode == 0 and check.get("expect", "") in output
    return {
        "status": "passed" if passed else "failed",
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
    claims = load_claims(claims_file)
    sources = topic_dir / "sources"
    if sources.exists():
        shutil.rmtree(sources)
    sources.mkdir()

    texts: dict[tuple[str, str], str | SourceError] = {}
    results: dict[str, Any] = {}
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
                    claim["id"], check, context or Path(scratch), confirm
                )
        results[claim["id"]] = result

    report = {"claims_sha256": digest(claims_file), "results": results}
    (topic_dir / "checks.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    return report


def problems(claims: list[dict[str, Any]], report: dict[str, Any]) -> list[str]:
    """List every claim whose evidence or command did not hold."""
    found = []
    for claim in claims:
        result = report["results"][claim["id"]]
        weight = "load-bearing" if claim["load_bearing"] else "supporting"
        if claim.get("source") and result["evidence"] != "quote-found":
            found.append(f"{claim['id']} ({weight}): {result['evidence']}")
        if result["command"]["status"] in ("failed", "not-run"):
            found.append(
                f"{claim['id']} ({weight}): command {result['command']['status']}"
            )
    return found
