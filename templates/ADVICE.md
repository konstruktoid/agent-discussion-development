# Advisory Template

The analyst writes `<topic>-ADVICE.md` to this structure. Section order is fixed: the reader gets
the recommendation before the reasoning, and the reasoning before the record of the argument.

Keep the headings. Drop a section only when it is genuinely empty, and say so in one line rather
than deleting the heading, so a reader can tell the difference between "nothing to report" and
"not considered".

Apply `instructions/written_language_instructions.md` throughout.

---

## First Line

```
[Analyst name] ([model]), [YYYY-MM-DD]: Advisory on [topic]. Discussion record: [<topic>.md].
```

## Recommendation

One paragraph. What the reader should do, specific enough to start on. No options, no hedging, no
list. If the honest recommendation is to do nothing yet, say that and say what to wait for.

Follow it with one line naming the weakest claim the recommendation rests on, and its confidence
tag. The reader is entitled to know where this is thin.

## Actions

A numbered list, ordered by what to do first. Each entry:

| Field | Content |
|-------|---------|
| Action | The imperative statement. One sentence. |
| First step | The concrete thing that starts it. A command, a document to read, a person to ask. |
| Effort | Rough order of magnitude: hours, days, weeks. Not a precise estimate. |
| Precondition | What must be true or done first, or "none". |

An action with no first step is a wish. An action with no effort figure cannot be scheduled against
anything else.

## Options Considered

A table or short list of the alternatives that lost, each with the specific reason. Include any
option the challenger argued for that the recommendation did not adopt, and say why.

An option rejected with a reason that would apply equally to the recommendation is not a reason.

## Trends and Horizon

Three subsections. Every claim carries a dated source, or the `[Unsourced]` tag if it is a prior.

### Now

In effect today, relevant within three months. Observed, not predicted.

### Near, three to twelve months

Announced, in progress, or following from something already in effect.

### Speculative

Beyond twelve months, or lower confidence at any horizon. Each entry names its **tripwire**: the
observable event that would tell the reader it is happening. A prediction without a tripwire does
not belong here.

If the area is stable and nothing is moving, write that in one line. It is a useful finding and it
stops the reader from waiting for a change that is not coming.

## What Would Change This

The conditions under which the recommendation stops being correct. Each one stated as something the
reader could actually notice: a benchmark result, a release, a price change, a measurement from
their own system. This section is what makes the advisory reusable in six months instead of stale.

## Dissent

Written by the challenger as a section titled `Dissent by [name]`. The analyst leaves the heading
in place and does not write the content.

Where the challenger accepted the recommendation after objecting, the analyst notes that here in one
line, because an objection that was raised and answered is stronger evidence than one never raised.

## Corrections During the Discussion

Claims that were made, challenged with evidence, and withdrawn or narrowed. For each: who made it,
who refuted it, and what the correction was.

This section is the reason to prefer this method over asking one model once. Keep it even when it is
short, and write "none" when nothing was withdrawn, which is itself a finding about how hard the
recommendation was tested.

## Open Questions

What the discussion could not settle, and what it would take to settle each one. Distinguish
questions that block the recommendation from questions that merely remain interesting.

## Sources

Every source cited in the advisory, with its date. A source used for a forward-looking claim and
carrying no date is listed with `[undated]` against it.
