# Claims File

`claims.json` lists every claim about the world that the advice makes. The draft refers to a claim
by its identifier, for example `[C1]`. `check_claims.py` rejects a file that does not follow this
structure.

```json
{
  "claims": [
    {
      "id": "C1",
      "text": "OpenSSH 10.0 made mlkem768x25519-sha256 the default key agreement.",
      "confidence": "Certain",
      "load_bearing": true,
      "source": {
        "type": "url",
        "location": "https://www.openssh.org/pq.html",
        "date": "2025-04-09",
        "quote": "the exact words, copied from the source"
      },
      "check": {
        "argv": ["sshd", "-t", "-f", "files/sshd_config"],
        "expect": ""
      }
    }
  ]
}
```

| Field | Rule |
|-------|------|
| `id` | `C` and a number, unique in the file. |
| `text` | One claim. Not stronger, broader, or more certain than its source. |
| `confidence` | `Certain` for direct evidence, `Likely` for a strong inference, `Guessing` for a gap, `Unsourced` for a prior. |
| `load_bearing` | `true` when the recommendation changes if the claim is false. |
| `source` | Optional. `type` is `url` (HTTPS) or `file` (a path relative to the context directory). |
| `source.date` | When the source was published, or `undated`. |
| `source.quote` | At least 20 consecutive characters, copied verbatim. No ellipsis: the checker searches for the exact text. |
| `check` | Optional. A command that settles the claim. |
| `check.argv` | The program and its arguments as a list. No shell runs it, so pipes and redirection do not work. |
| `check.expect` | Required. Text the output must contain. The command must also exit 0. Use `""` only when the exit status alone settles the claim. |

A claim with neither `source` nor `check` must be `Unsourced`. Prefer `check` whenever a command can
settle the claim, and above all for a load-bearing claim marked `Likely` or `Guessing`: that is the
claim the reader most needs a way to verify. Each command runs in a sandbox with a read-only copy of the context, no network, and no
environment, or after a person approves it, so write one that a reader can judge at a glance and
that needs neither the network nor a file outside the context. Name a program installed in
`/usr/local/bin`, `/usr/bin`, `/bin`, `/usr/sbin` or `/sbin`, such as `grep`: a shell function or alias, or
a program installed elsewhere, does not exist there, and the claim is refused.
