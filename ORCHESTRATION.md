# Orchestration

How to operate `advise.py`, what each session may do, and where the protection ends. The method is
in `README.md`.

## Requirements

| Component | Needed for |
|-----------|------------|
| Python 3.11 or later | Everything. No packages. |
| `claude` | The author and the first reviewer. Must support `--restricted`; its flags were read from version 2.1.353. |
| `copilot` | A second reviewer on that interface. |
| `git` | One commit per phase. Not needed with `--no-commit`. |
| `pdftotext` | Sources that are PDF files. Without it they are `source-unreadable`. |

Each interface must already be signed in. The script does not handle credentials.

## Commands

| Command | Effect |
|---------|--------|
| `new TOPIC` | Creates `advice/TOPIC/CRITERIA.md`. |
| `run TOPIC` | Runs every phase that has not completed, then writes `ADVICE.md`. |
| `check TOPIC` | Fetches the sources again and repeats the checks. No model is involved. |
| `decide TOPIC applied\|rejected\|deferred` | Appends to `advice/DECISIONS.tsv`. `applied` requires `--url`. `--recheck` is always required. |
| `report` | Totals the decisions and lists the topics whose recheck date has passed. |

| Option of `run` | Meaning |
|-----------------|---------|
| `--second-reviewer INTERFACE:MODEL` | Required, or set `ADVICE_SECOND_REVIEWER`. Choose a strong model from another family. `auto` is refused, because a router can change the model between calls. |
| `--author-model MODEL` | Used by the author and the first reviewer. Default `CLAUDE_MODEL`, then `opus`. |
| `--context DIR` | The directory the advice is about. The author can read it, `file` sources resolve inside it, and approved commands run in it. |
| `--max-lookups N` | Web lookups the author is told to stay under. Default 20. An instruction, not a limit. |
| `--max-usd N` | Spending limit for each author session, enforced by Claude Code. Default 5. |
| `--no-commit` | Leaves the files uncommitted. |

A stopped run continues when repeated. To redo a phase, delete its output first. `run` checks the
evidence twice and asks about each command both times, because the claims can change in between.

## Permissions

| Session | Can | Cannot |
|---------|-----|--------|
| Author | Search and fetch the web, read the topic and context directories, write the files named for the phase | Run commands, write `checks.json` or a review, use MCP servers |
| Reviewer | Read a temporary copy of the criteria, draft, claims, checks, and sources | Run commands, use the web, write files, see the other review |

The earlier format gave both participants a shell and unrestricted web access, and each read what the
other wrote. A page that carried instructions could therefore reach two sessions able to run
commands. Here the only session that reads the web cannot run anything, and the sessions that read
its output can only answer.

Commands come from `claims.json`, which a model wrote after reading the web. Each is shown as its
argument list and runs only after you type `yes`. Without a terminal, none runs. Approval is the
whole protection: an approved command runs as you, with your environment, in the context directory.

The number of refused tool calls is recorded per session and printed as a warning when it is not
zero. In the earlier format the analyst's research was refused for a whole run before anyone noticed.

## Files

In `advice/TOPIC/`:

| File | Written by | Committed |
|------|------------|-----------|
| `CRITERIA.md` | You | Yes |
| `draft.md`, `claims.json`, `response.json` | Author | Yes |
| `checks.json` | Script | Yes |
| `sources/` | Script, replaced at each check | No. Full pages are other people's text. |
| `review-a.json`, `review-b.json`, `rebuttal-a.json`, `rebuttal-b.json` | Script, from the reply | Yes |
| `ADVICE.md` | Script | Yes |
| `state.tsv` | Script, one row per session, including failed ones | Yes |
| `.logs/` | Script. Full transcripts, mode 0700. | No |

A commit covers the topic directory only, so other staged work is not included.

## Checks

| Quote result | Meaning |
|--------------|---------|
| `quote-found` | The words are in the source, ignoring case, spacing, and typography. |
| `quote-missing` | The source was read and the words are not in it. |
| `quote-too-short` | Fewer than 20 characters. A figure alone matches by accident. |
| `source-unreadable` | The source could not be fetched or converted. The reason is in `checks.json`. |
| `unsourced` | The claim names no source. |

A command is `passed` when it exits 0 and its output contains `expect`, and otherwise `failed`. It is
`not-run` when you did not approve it.

`check` is worth repeating before acting on old advice. arXiv:2603.12123 reported a significant
advantage in its first version, and its second version, dated 2026-10-01, withdrew it. An unversioned
URL returns the new text, and the old quote is then missing.

## Cost

`state.tsv` records what each interface reports: United States dollars for Claude Code and AI credits
for Copilot. The total converts credits at 0.01 United States dollars, the rate in
[GitHub's billing documentation](https://docs.github.com/en/copilot/concepts/billing-and-usage/organizations-and-enterprises/billing).
It is an estimate: included credits and plan discounts are not considered.

## Limits

- The author reads the context directory and can fetch any URL. A page that carries instructions could
  try to make it send file contents out in a URL. Use a context directory whose contents are public.
- Reviewers have no web access, so they cannot find evidence the author missed. They can report that
  an option or an assumption was not examined.
- The script fetches HTTPS URLs that resolve to public addresses. The address can change between the
  lookup and the connection, so do not rely on this to protect internal services.
- A page that needs a browser, a sign-in, or JavaScript is `source-unreadable` or `quote-missing`.
- Copilot's path restriction allows the system temporary directory by default. Only one reviewer's copy
  exists there at a time.
- A reply that does not match the expected structure stops the run. Its transcript is in `.logs/`, and
  repeating the run repeats that session.
- The script cannot tell whether two models belong to different families. It refuses only an identical
  one.

## Tests

```bash
python3 -m unittest discover -s tests
```

The tests start no agent. They cover parsing, validation, the checks, the reviewers' copy, the tool
lists, and commit scope. They do not show that an interface honours its permission options or that the
advice is any good.
