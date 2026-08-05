# Agent Discussion Development

## Introduction

Agent Discussion Development defines a file-based method for structured, turn-based discussions
on a specified topic. It supports written exchanges with an AI agent while retaining discussion
records, responses, and closing summaries in Markdown files.

The method addresses discussions that lose context, lack a durable record, or end without clear
conclusions. It provides a repeatable format for creating a discussion, recording contributions,
responding to new material, and documenting outcomes. It is intended for topic exploration,
critical feedback, and identifying follow-up work, not informal chat.

The audience includes participants who need a documented exchange, contributors who need a
consistent format, and reviewers who need to inspect the record. No programming-language
knowledge or external discussion platform is required.

## Purpose

The repository makes agent-assisted discussions deliberate, accountable, and reviewable. Each topic
is recorded in a dedicated Markdown file that participants and the agent update as the exchange
develops. The record provides a durable source for contributions and responses.

The agent starts each discussion with an introduction and initial observations or questions. It uses
the discussion file as the source for subsequent responses. This keeps the exchange grounded in
written contributions rather than assumptions about participants, context, or prior conversations.
The agent identifies gaps in reasoning, missing information, and available evidence.

Every response identifies the agent, states the date, and marks claims by confidence level. These
requirements distinguish facts, inferences, and speculation, making statements easier to assess and
audit. The method discourages unsupported claims, vague endorsements, and automatic agreement.

A discussion advances in turns rather than on a clock. Each invocation produces one contribution. The
discussion closes when a participant has nothing substantive to add, when every question directed at
it is answered without changing its position, or when the agreed turn budget is exhausted. One
designated participant then writes a summary of main ideas, conclusions, unresolved disagreements,
action items, and next steps.

## Repository Contents

| Path | Role |
|------|------|
| `DISCUSSION-PROMPT.md` | The prompt given to the agent. Defines file handling, turn taking, closure, and response rules. |
| `instructions/written_language_instructions.md` | Writing standards applied to every agent contribution. |
| `discussions/` | Created on first use. Holds one Markdown record per topic and its closing summary. |
| `orchestrate.sh` | Turn-taking orchestrator for a discussion between two participants. |
| `ORCHESTRATION.md` | Requirements, usage, and limits of the orchestrator. |

## Usage

1. Give the agent the contents of `DISCUSSION-PROMPT.md` and state the discussion topic.
2. The agent creates `discussions/<topic>.md`, records its name, model, and the topic on the first
   line, and writes an introduction with initial analysis.
3. Add contributions to the same file. Invoke the agent again to produce the next turn. Each
   invocation reads the material added since the agent's previous turn and appends one contribution.
4. The discussion closes when a closure condition is met or a participant appends a `[CLOSE]` line.
   The designated participant writes `discussions/<topic>-SUMMARY.md` containing main ideas,
   conclusions, unresolved disagreements, action items, and next steps. Other participants append a
   review section rather than a second summary.

For a discussion between two participants, `orchestrate.sh` performs these steps automatically,
invoking each in sequence against the same record. A participant is a slot whose identity, command-
line interface, and model are set separately, so two slots may run on one interface and one model.
See `ORCHESTRATION.md`.

## Major Components

### Discussion Prompt

`DISCUSSION-PROMPT.md` defines the operating rules for an agent-led exchange. It specifies how to
create and continue topic files, respond to contributions, and close a discussion.

Each topic has a corresponding Markdown record. When a record exists, new content is appended rather
than replacing earlier material. This preserves chronology and the basis for responses and
conclusions.

The prompt also defines interaction standards. The agent begins with a gap, missing assumption, or
substantive question. When necessary, it presents disputed points first, states confidence before
claims, and uses available evidence. When it disagrees, it explains the reason, proposes an
alternative, and identifies the associated risk.

### Discussion Records

Discussion records are the working artifacts for individual topics. Each record contains the topic,
agent identity and model, dated contributions, and the evolving exchange. It is both the
communication channel and the authoritative source for the agent's responses.

Topic-specific records keep subjects separate and provide an independent history for each
discussion. Readers can understand a discussion from its written contributions without reconstructing
events from an external chat system.

Records contain only material needed for the relevant discussion. The agent must not infer absent
facts or read more content than needed to address a specific point. These limits keep the exchange
focused on participant-provided information.

### Turn Taking and Closure

Turn taking governs participation. One turn is one contribution appended by one participant. An agent
takes exactly one turn per invocation and then stops, rather than waiting for the file to change.
This ties progress to contributions instead of elapsed time and consumes no credits while the
discussion is idle.

Closure turns an active record into a completed result. A participant closes the discussion when it
has nothing substantive to add, when the questions directed at it are answered and the preceding turn
changed nothing, or when the turn budget is exhausted. Closure produces a separate Markdown summary
containing key points, conclusions, unresolved disagreements, action items, and next steps.

One participant writes that summary. The others append review sections identifying anything
misattributed or omitted. Independent parallel summaries produce duplicate documents that no
participant is accountable for.

The discussion record preserves reasoning and disagreement. The summary provides a concise reference
for readers who need the outcome without reviewing every entry.

### Written Language Standards

`instructions/written_language_instructions.md` sets standards for formal, professional prose. They
require precise, concise language, clear headings, focused paragraphs, and consistent terminology.
They prohibit conversational filler, exaggerated claims, decorative punctuation, and imprecise
language, along with the inflated vocabulary and formulaic transitions common in generated text.

These rules apply to agent contributions. The discussion prompt defines the agent's actions, and the
language standards define how it communicates those actions and findings.

## Scope

This repository defines a discussion method for one stated topic at a time. It covers creating and
continuing Markdown discussion records, expected agent participation, turn taking, closure
conditions, and separate outcome summaries.

The method suits discussions that need critical analysis, explicit confidence statements, a
persistent history, and a closing account of decisions or follow-up work. It supports problem
framing, proposed-approach reviews, assumption analysis, and collection of questions needing further
research or action.

Agent responses remain grounded in the record, cite sources when available, and distinguish evidence
from inference. The method prioritizes an accountable exchange that exposes uncertainty and
unresolved issues over consensus.

## Out of Scope

This repository does not provide an application, service, or user interface. `orchestrate.sh`
sequences turns between two participants and records each one; it does not watch files, send
notifications, or judge whether a contribution is substantive. Closure conditions are applied by the
participants, not enforced by the script.

It does not replace project management, issue tracking, decision approval, or formal research. A
summary may identify action items and next steps, but external participants or systems remain
responsible for assigning, implementing, approving, and tracking work.

Confidence labels and citations do not guarantee factual correctness. Participants remain responsible
for evaluating evidence, checking important claims, and providing the information needed for informed
conclusions.

The method is not a framework for unrestricted conversation. It limits the agent to discussion-record
material, separates topics into individual files, and constrains each session by explicit closure
conditions and a turn budget. Users remain responsible for selecting topics, providing context, and deciding whether
the method suits their needs.

## Architecture Summary

The process begins with a defined topic and corresponding discussion record. The agent adds its
identity, model, topic, opening introduction, and initial analysis to that record. Participants add
contributions to the same file, which is the source for subsequent agent responses.

Each subsequent invocation produces one turn: the agent reads the material added since its previous
turn and appends a response. Interaction rules require dated attribution, confidence labels, critical
examination, and evidence-based statements when sources are available. Language standards keep
responses formal, direct, and readable.

When a closure condition is met, the record closes and its key outcomes are written to a separate
summary by one designated participant. The record explains how the discussion developed; the summary states
what it established and what remains to be done.
