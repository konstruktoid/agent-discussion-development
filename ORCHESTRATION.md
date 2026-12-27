# Orchestration

How to operate `advise.py`, what each session may do, and where the protection ends. The method is
in `README.md`.

## Requirements

| Component | Needed for |
|-----------|------------|
| Python 3.11 or later | Everything. No packages. |
| `claude` | The author, the first reviewer, and `claude:` panel members. Must support `--restricted`; its flags were read from version 2.1.353. |
| `copilot` | A second reviewer or a panel member on that interface. Its flags were read from version 1.0.129. |
| `git` | One commit per phase, unless git ignores the directory, which it does for `advice/` by default. Not needed with `--no-commit`. |
| `pdftotext` | Sources that are PDF files. Without it they are `source-unreadable`. |

Each interface must already be signed in. The script does not handle credentials.

## Commands

| Command | Effect |
|---------|--------|
| `ask "QUESTION" --with I:M --with I:M` | Runs every phase of the question that has not completed, then writes `RESULT.md`. |
| `new TOPIC` | Creates `advice/TOPIC/CRITERIA.md`. |
| `run TOPIC` | Runs every phase that has not completed, then writes `ADVICE.md`. |
| `check TOPIC` | Fetches the sources again and repeats the checks, for a topic or a question's directory. No model is involved. Without `--context` it uses the one recorded by the run, and a run made without one runs its approved commands in a scratch directory again. It stops before rewriting anything when a claim has a file source and no context is known. A finished `ADVICE.md` or `RESULT.md` is rewritten with the new results. |
| `summarize TOPIC` | Asks the summary's model again and rewrites `summary.md` and `RESULT.md` for a question's directory, leaving every earlier phase as it is. It stops when the question has not finished its replies. Without `--context` it uses the one recorded by the run. Takes `--max-usd` and `--no-commit`. |
| `decide TOPIC applied\|rejected\|deferred` | Appends to `advice/DECISIONS.tsv`. `applied` requires `--url`. `--recheck` is always required. |
| `report` | Totals the decisions and lists the topics whose recheck date has passed. |

| Option of `ask` | Meaning |
|-----------------|---------|
| `--with INTERFACE:MODEL` | A panel member. 2 to 4, all different. The first also writes the frame, and the second the summary. `auto` is refused. |
| `--output forecast\|suggestion\|both` | Default `both`. |
| `--context DIR` | Readable by every model. It must not contain `advice/` or lie inside this question's directory, or the models could read each other's positions. |
| `--exclude-url URL` | An address the panel must not use, with everything under it on the same host (`example.com/a` covers `example.com/a/b`, not `example.com/ab` or `example.com.au`). With a query, it covers that page whenever the same parameters are given, in any order; `utm_*` and click identifiers are ignored. A wildcard or an IPv6 address is refused. Repeat for more. Every model is told, Copilot is also given `--deny-url`, and a reply that cites one is refused. Claude Code has no per-address block, so a Claude model can still read the page without citing it. |
| `--max-lookups N`, `--max-usd N`, `--no-commit` | As for `run`. `--max-usd` applies to each Claude Code session; Copilot sessions have no enforced limit. |

`ask.json` records the question, the output, the panel, and the excluded addresses. Resuming with a
different output, panel, or excluded address stops the run and prints the options it was started with.

The frame is shown in the terminal. Type `a` to accept it, `e` to edit `frame.json` in `$VISUAL` or
`$EDITOR`, or `q` to stop and keep it. Without a terminal the run stops before any research.

| Option of `run` | Meaning |
|-----------------|---------|
| `--second-reviewer INTERFACE:MODEL` | Required, or set `ADVICE_SECOND_REVIEWER`. Choose a strong model from another family. `auto` is refused, because a router can change the model between calls. |
| `--author-model MODEL` | Used by the author and the first reviewer. Default `CLAUDE_MODEL`, then `opus`. |
| `--context DIR` | The directory the advice is about. The author can read it, `file` sources resolve inside it, and commands run with it as their read-only working directory. |
| `--max-lookups N` | Web lookups the author is told to stay under. Default 20. An instruction, not a limit. |
| `--max-usd N` | Spending limit for each Claude Code session, enforced by Claude Code. Default 5. |
| `--no-commit` | Leaves the files uncommitted. |

A stopped run continues when repeated. A phase counts as complete only after the script has
validated its output and recorded it in `progress.json`, so a file left by a failed session is not
taken as done. To redo a phase, delete one of its outputs: that phase reruns, and every later phase
reruns from scratch, because it depended on the old output. Before rerunning, the later phases are
removed from `progress.json`, so a redo that fails does not look complete, and recorded there under
`cleanup` until their old files are deleted, so a redo that is stopped halfway does not reuse them. A
fresh clone lacks the `sources` directory, which is not committed, so the evidence check runs again
there, also when no source was saved. The later phases are kept if the results are the same, and rerun
if they differ. If a source that was read before cannot be read, or a command that ran before gives no
exit status, the run stops and changes nothing. If only one of the two reviews was finished, both are
redone, so that both reviewers read the same pages. A revision that was stopped after it changed
`claims.json` resumes without this check, because the recheck after it covers the accepted claims. `run` checks the evidence twice and asks
about each command both times, because the claims can change in between.

## Permissions

| Session | Can | Cannot |
|---------|-----|--------|
| Author | Search and fetch the web, read the topic and context directories, write the files named for the phase | Run commands, write `checks.json` or a review, use MCP servers |
| Reviewer | Read a temporary copy of the criteria, draft, claims, checks, and sources | Run commands, use the web, write files, see the other review |
| Panel member, frame and research | Search and fetch the web, read a temporary copy of the question and frame, read the context directory | Run commands, write files, see another member's work |
| Panel member, reply | Search and fetch the web, read a temporary copy of the positions, checks, and sources, read the context directory | Run commands, write files |
| Panel member, disprove and summary | Read a temporary copy of the positions, checks, and sources, read the context directory | Run commands, use the web, write files |

A page a reply cites with its exact words (`https://example.org/page: "the words"`) is fetched by the script, which looks the words up and reports the result like any other quote.

Panel members reply with JSON, except for the summary, and the script writes their files after
validating them. For Copilot
research, web search is served by the built-in GitHub MCP server, so that server stays on and the
other built-in server, `githubiq`, is turned off. Only `view`, `grep`, `glob`, `web_search`, and
`web_fetch` are available to the model; the server's GitHub tools are not, and the shell is denied.
Every other Copilot session turns off all built-in servers. Copilot still starts servers from your
own MCP configuration, but their tools are not made available.

The earlier format gave both participants a shell and unrestricted web access, and each read what the
other wrote. A page that carried instructions could therefore reach two sessions able to run
commands. Here the only session that reads the web cannot run anything, and the sessions that read
its output can only answer.

Commands come from `claims.json`, which a model wrote after reading the web. On Linux with
bubblewrap (`bwrap`) each runs without asking, with no shell, in a sandbox: the system directories
and `/etc` and `/sys` read-only, the context directory read-only at `/work`, an empty writable `/tmp`
that is lost afterwards, no network, no home directory, no environment variables, no other processes,
and a 600 second limit. The script probes `bwrap` first. If it cannot create namespaces, which some
distributions restrict, each command is shown as its argument list and runs only after you type
`yes`, as you, with your environment, and without a terminal none runs. In both cases `checks.json`
records `approval` as `sandbox` or `person`. A command that needs the network or a file outside the
context fails in the sandbox; a URL source is the way to check a web page. A claim whose command names
a program not installed in `/usr/local/bin`, `/usr/bin`, `/bin`, `/usr/sbin`, or `/sbin` is refused
when the reply arrives, because a shell function, an alias, or a program in your home directory does
not exist in the sandbox. Without bubblewrap your own `PATH` is checked instead.

The number of refused tool calls is recorded per session and printed as a warning when it is not
zero. In the earlier format the analyst's research was refused for a whole run before anyone noticed.

## Files

In a question's directory:

| File | Written by | Committed |
|------|------------|-----------|
| `ask.json` | Script: the question, the output, the panel, and the excluded addresses | Yes |
| `frame.json` | First model, then you | Yes |
| `predictions.json` | First model, then you, only when the frame defers its predictions | Yes |
| `pN/position.md`, `pN/claims.json`, `pN/initial.json`, `pN/estimate.json`, `pN/disproof.json`, `pN/final.json` | Script, from member N's replies | Yes |
| `pN/checks.json` | Script | Yes |
| `pN/sources/` | Script | No |
| `summary.md` | Second model | Yes |
| `RESULT.md` | Script | Yes |
| `progress.json`, `state.tsv` | Script | Yes |
| `.logs/` | Script. Full transcripts, mode 0700. | No |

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
| `progress.json` | Script, the phases that completed and the context directory, relative to the repository | Yes |
| `.logs/` | Script. Full transcripts, mode 0700. | No |

A commit covers the topic directory only, so other staged work is not included. `advice/` is in `.gitignore`: a question's files are not committed, because they can cite unofficial copies of benchmarks. To keep one in history, add that file by name with `git add -f`; later phases then commit changes to the files you added and nothing else. Command output is written to `command-output.json`, and logs to `.logs/`; neither is ever committed, so do not add them. A resumed `ask` or `run` without `--context` uses the context the first run recorded.

## Checks

| Quote result | Meaning |
|--------------|---------|
| `quote-found` | The words are in the source, ignoring case, spacing, and typography. |
| `quote-missing` | The source was read and the words are not in it. |
| `quote-too-short` | Fewer than 20 characters. A figure alone matches by accident. |
| `source-unreadable` | The source could not be fetched or converted. The reason is in `checks.json`. |
| `short-quote-found` | Only for evidence quoted in a disproof or reply: a phrase of 8 to 19 characters found as whole words. It is weaker than `quote-found`, which needs 20 characters. |
| `unsourced` | The claim names no source. |

A disproof must give evidence the script can check: a quote from a page or saved source, or a claim
whose quote was found or whose command passed. A disproof with neither, such as a path into the
collection with a paraphrase, is refused and the member is asked once to repair it.

A disproof whose evidence quotes a page or saved source in words the check did not find, for any
status other than `quote-found` or `short-quote-found`, counts as `unsupported`, not `disproved`.
`RESULT.md` gives the check that would settle it: find the quoted words in the cited source.

Requests to one host are spaced at least 2 seconds apart. A `429` or `503` is retried up to three
times, after the server's `Retry-After` or a doubling wait from 5 seconds, capped at 60.

A command is `passed` when it exits 0 and its output contains `expect`, and otherwise `failed`. It is
`not-run` when it needed approval and you did not give it. A claim whose `check` has no `expect` is
refused; `""` means that the exit status alone decides.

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
- The script fetches HTTPS URLs that resolve to public addresses, and connects to the address it
  checked. Behind an HTTPS proxy the proxy resolves the name, and the check does not apply.
- Researching models fetch pages themselves, outside this check. Copilot research runs with
  `--allow-all-urls`. Use a machine whose network gives no access worth protecting.
- A page that needs a browser, a sign-in, or JavaScript is `source-unreadable` or `quote-missing`.
- Copilot's path restriction allows the system temporary directory by default. Only one session's copy
  exists there at a time, and sessions run one after another.
- A reply that does not match the expected structure stops `run`. In `ask`, the model is asked once,
  without web access, for a corrected reply, and a second failure stops the run. The error that
  caused the repair is in `.logs/PHASE-repair-pN.reason`, the transcripts are in `.logs/`, and
  repeating the run repeats the failed session. A summary with a `## Forecast` heading when the
  frame skipped the forecast is repaired the same way.
- The script guesses a model's family from its name, and warns when two look alike or one is unknown.
  It refuses only an identical one.
- The disprove pass labels positions `P1`, `P2`, but a model may recognise its own style or another's.

## Tests

```bash
python3 -m unittest discover -s tests
```

The tests start no agent. They cover parsing, validation, the checks, the reviewers' and panel's
copies, the tool lists, phase completion, every `ask` phase with supplied replies, and commit scope. They do not show that an interface honours its permission options or that the
advice is any good.
