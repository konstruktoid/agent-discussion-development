#!/usr/bin/env bash
#
# Turn-taking orchestrator for file-based agent discussions.
#
# Invokes two agent CLIs alternately against one Markdown discussion record.
# Exactly one agent runs at a time, so concurrent writes cannot occur.
# See ORCHESTRATION.md for design notes and limits.

set -Eeuo pipefail
shopt -s inherit_errexit # Bash 4.4 or later

readonly PROGNAME="${0##*/}"

# A discussion slug becomes a filename, so it may not contain a path separator
# and may not be a traversal component. Length is bounded so the resulting path
# stays well inside any filesystem limit.
readonly TOPIC_PATTERN='^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$'
readonly COUNT_PATTERN='^[0-9]+$'

# take_turn statuses. Any other non-zero status is a failure.
readonly TURN_CONTINUE=0
readonly TURN_CLOSED=10

REPO=''
DISCUSSIONS=''
STATE_DIR=''
LOG_DIR=''
DISCUSSION_FILE=''
REL_DISCUSSION=''
REL_SUMMARY=''
STATE_FILE=''
TODAY=''

TOPIC=''
SUBJECT=''
ROUNDS=6
FIRST='copilot'
SECOND=''
CLOSER=''
COMMIT=1
DRY_RUN=0
TAIL=300
CLAUDE_MODEL="${CLAUDE_MODEL:-opus}"
COPILOT_MODEL="${COPILOT_MODEL:-auto}"

err() {
  printf '%s: %s\n' "${PROGNAME}" "$*" >&2
}

# Reports the failure and exits with a deliberate status.
# Arguments: exit status, message
die() {
  local status="$1"
  shift
  err "$*"
  exit "${status}"
}

trap 'err "failed at line ${LINENO}: ${BASH_COMMAND}"' ERR

usage() {
  cat <<'EOF'
Usage: ./orchestrate.sh --topic <slug> [options]

Required:
  --topic <slug>        Discussion file slug. Uses discussions/<slug>.md.

Options:
  --subject <text>      Subject statement for a new discussion. Required when
                        the discussion file does not yet exist.
  --rounds <n>          Maximum rounds. One round is one turn per agent.
                        Default 6.
  --first <agent>       Agent that opens: claude or copilot. Default copilot.
  --closer <agent>      Agent that writes the summary. Default: the agent that
                        did not open.
  --tail <n>            When resuming a discussion that has no recorded turns,
                        start both agents this many lines from the end instead
                        of at line 1. Default 300. Use 0 to read from the start.
  --no-commit           Do not create a git commit after each turn.
  --dry-run             Print the prompts and the invocation plan without
                        calling either agent.
  -h, --help            Show this message.

Environment:
  CLAUDE_MODEL          Model alias for Claude Code. Default opus.
  COPILOT_MODEL         Model for Copilot CLI. Default auto.

Termination:
  The run stops at the round cap, when an agent appends a [CLOSE] line, or when
  an agent appends nothing. A summary phase then runs unless the run was stopped
  by a signal.

Exit status:
  0 success, 64 usage error, 65 invalid input, 69 discussion record missing,
  127 a required command is not installed.
EOF
}

# Arguments: option name, the caller's remaining argument count
require_value() {
  local option="$1" count="$2"
  ((count >= 2)) || die 64 "${option} requires a value"
}

# Writes the configuration globals. Rejects an unknown option rather than
# ignoring it, so a typo does not silently run with a default.
parse_args() {
  while (($# > 0)); do
    case "$1" in
      --topic)
        require_value "$1" $#
        TOPIC="$2"
        shift 2
        ;;
      --subject)
        require_value "$1" $#
        SUBJECT="$2"
        shift 2
        ;;
      --rounds)
        require_value "$1" $#
        ROUNDS="$2"
        shift 2
        ;;
      --first)
        require_value "$1" $#
        FIRST="$2"
        shift 2
        ;;
      --closer)
        require_value "$1" $#
        CLOSER="$2"
        shift 2
        ;;
      --tail)
        require_value "$1" $#
        TAIL="$2"
        shift 2
        ;;
      --no-commit)
        COMMIT=0
        shift
        ;;
      --dry-run)
        DRY_RUN=1
        shift
        ;;
      -h | --help)
        usage
        exit 0
        ;;
      *)
        err "unknown argument: $1"
        usage >&2
        exit 64
        ;;
    esac
  done
}

# Validates every value that reaches a path or an arithmetic context. Both are
# interpreters: a path joins into the filesystem, and arithmetic evaluation
# expands array subscripts, so neither may receive an unchecked value.
validate_config() {
  [[ -n ${TOPIC} ]] || die 64 '--topic is required'
  [[ ${TOPIC} =~ ${TOPIC_PATTERN} ]] ||
    die 65 "invalid --topic: ${TOPIC}"
  [[ ${TOPIC} != *..* ]] || die 65 "invalid --topic: ${TOPIC}"

  [[ ${ROUNDS} =~ ${COUNT_PATTERN} ]] || die 65 "--rounds is not a number: ${ROUNDS}"
  ((ROUNDS >= 1)) || die 65 '--rounds must be at least 1'
  [[ ${TAIL} =~ ${COUNT_PATTERN} ]] || die 65 "--tail is not a number: ${TAIL}"

  case "${FIRST}" in
    claude | copilot) ;;
    *) die 65 '--first must be claude or copilot' ;;
  esac

  SECOND="$(other_agent "${FIRST}")"
  [[ -n ${CLOSER} ]] || CLOSER="${SECOND}"

  case "${CLOSER}" in
    claude | copilot) ;;
    *) die 65 '--closer must be claude or copilot' ;;
  esac
}

# PATH is deliberately not overridden. This script runs interactively from a
# working copy, and both agent CLIs are commonly installed under a user prefix
# that a fixed PATH would hide.
check_dependencies() {
  local command_name
  local -a required=()

  ((DRY_RUN == 1)) || required+=(claude copilot)
  ((COMMIT == 0)) || required+=(git)

  for command_name in ${required[@]+"${required[@]}"}; do
    command -v -- "${command_name}" >/dev/null 2>&1 ||
      die 127 "${command_name} is not installed or not on PATH"
  done

  if ! command -v -- jq >/dev/null 2>&1; then
    err 'jq is not installed: cost and token figures will be recorded as "-"'
  fi
}

# Derives every path from the script's own location and the validated topic, and
# creates the directories the run writes to.
prepare_paths() {
  local script_dir
  script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
  REPO="${script_dir}"
  readonly REPO

  DISCUSSIONS="${REPO}/discussions"
  STATE_DIR="${DISCUSSIONS}/.state"
  LOG_DIR="${DISCUSSIONS}/.logs"
  DISCUSSION_FILE="${DISCUSSIONS}/${TOPIC}.md"
  REL_DISCUSSION="discussions/${TOPIC}.md"
  REL_SUMMARY="discussions/${TOPIC}-SUMMARY.md"
  STATE_FILE="${STATE_DIR}/${TOPIC}.tsv"
  TODAY="$(date +%Y-%m-%d)"
  readonly DISCUSSIONS STATE_DIR LOG_DIR DISCUSSION_FILE
  readonly REL_DISCUSSION REL_SUMMARY STATE_FILE TODAY

  mkdir -p -- "${DISCUSSIONS}" "${STATE_DIR}"
  # The logs hold whole agent transcripts, so they are created readable by their
  # owner only. They are untracked; see .gitignore. The parent exists by the
  # line above, so this is a single atomic mkdir rather than "-p -m", which
  # applies the mode only to the deepest directory it creates (SC2174), and
  # rather than a create-then-chmod that leaves the directory briefly readable.
  mkdir -m 0700 -- "${LOG_DIR}" 2>/dev/null ||
    [[ -d ${LOG_DIR} ]] ||
    die 73 "cannot create ${LOG_DIR}"

  if ((COMMIT == 1)) && ! git -C "${REPO}" rev-parse --git-dir >/dev/null 2>&1; then
    die 69 "${REPO} is not a git repository: rerun with --no-commit"
  fi

  if [[ ! -f ${DISCUSSION_FILE} && -z ${SUBJECT} ]]; then
    die 69 "${REL_DISCUSSION} does not exist: pass --subject to open a new discussion"
  fi
}

display_name() {
  case "$1" in
    claude) printf 'Claude Code\n' ;;
    copilot) printf 'Copilot\n' ;;
    *) printf '%s\n' "$1" ;;
  esac
}

other_agent() {
  case "$1" in
    claude) printf 'copilot\n' ;;
    *) printf 'claude\n' ;;
  esac
}

line_count() {
  local count
  if [[ ! -f ${DISCUSSION_FILE} ]]; then
    printf '0\n'
    return 0
  fi
  count="$(wc -l <"${DISCUSSION_FILE}")"
  printf '%s\n' "${count//[[:space:]]/}"
}

# Line after which material is new to this agent. 1 if the agent has not spoken.
# Rows whose line counts are "-", written by the summary and review phases, are
# skipped: they say nothing about how far into the record the agent has read.
resume_line() {
  local agent="$1" last=0
  if [[ -f ${STATE_FILE} ]]; then
    last="$(awk -F'\t' -v a="${agent}" \
      '$2 == a && $4 ~ /^[0-9]+$/ { n = $4 } END { print n + 0 }' \
      "${STATE_FILE}")"
  fi
  printf '%s\n' "$((last + 1))"
}

# round, agent, line before, line after, seconds, cost, cost unit, input tokens,
# output tokens. Unavailable quantities are recorded as "-" rather than 0.
record_turn() {
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
    "$1" "$2" "$3" "$4" "${5:--}" "${6:--}" "${7:--}" "${8:--}" "${9:--}" \
    >>"${STATE_FILE}"
}

# Prints "cost<TAB>unit<TAB>input_tokens<TAB>output_tokens" from an agent's JSON
# log. The two interfaces report different quantities in different units, so no
# common currency is invented here. A log this cannot parse yields "-" fields
# rather than a failed run: the usage figures are a record, not a result.
extract_usage() {
  local agent="$1" log="$2" out=''
  if ! command -v -- jq >/dev/null 2>&1 || [[ ! -s ${log} ]]; then
    printf -- '-\t-\t-\t-\n'
    return 0
  fi
  case "${agent}" in
    claude)
      out="$(jq -rs '
        (map(select(.type == "result")) | last) // {} |
        [ (.total_cost_usd // "-"),
          "usd",
          ( if .usage then
                (.usage.input_tokens // 0)
                + (.usage.cache_read_input_tokens // 0)
                + (.usage.cache_creation_input_tokens // 0)
            else "-" end ),
          (.usage.output_tokens // "-") ] | @tsv' "${log}" 2>/dev/null)" || out=''
      ;;
    copilot)
      out="$(jq -rs '
        [ ( ((map(select(.type == "session.usage_checkpoint")) | last) // {})
            | (.data.totalNanoAiu // 0) / 1000000000 ),
          "aiu",
          "-",
          ( map(select(.type == "assistant.message"))
            | map(.data.outputTokens // 0) | add // "-" ) ] | @tsv' \
        "${log}" 2>/dev/null)" || out=''
      ;;
  esac
  if [[ -n ${out} ]]; then
    printf '%s\n' "${out}"
  else
    printf -- '-\t-\t-\t-\n'
  fi
}

# Commits the discussion record and, once it exists, the summary. A commit that
# fails is reported but does not stop the run: the agents' work is already on
# disk, and losing it to a version control error would be worse than an
# uncommitted tree.
commit_turn() {
  local agent="$1" label="$2" rel
  ((COMMIT == 1)) || return 0
  # Stage each path separately. A single missing pathspec aborts the whole add,
  # and the summary file does not exist until the closing turn.
  for rel in "${REL_DISCUSSION}" "${REL_SUMMARY}"; do
    if [[ -f ${REPO}/${rel} ]]; then
      git -C "${REPO}" add -- "${rel}" || err "git add failed for ${rel}"
    fi
  done
  # Non-zero means there is something staged, which is the case that commits.
  if git -C "${REPO}" diff --cached --quiet; then
    return 0
  fi
  git -C "${REPO}" commit -q -m "$(display_name "${agent}"): ${label} (${TOPIC})" ||
    err "git commit failed for ${label}"
  return 0
}

build_turn_prompt() {
  local agent="$1" round="$2" from_line="$3"
  local me other
  me="$(display_name "${agent}")"
  other="$(display_name "$(other_agent "${agent}")")"

  cat <<EOF
You are participating in a written discussion as "${me}". Today is ${TODAY}.

Discussion record: ${REL_DISCUSSION}
Rules: DISCUSSION-PROMPT.md, sections "Turn Taking", "Closure", and "Response
Rules". Writing standards: instructions/written_language_instructions.md. Both
apply to everything you write.

TURN BUDGET. This is turn ${round} of at most ${ROUNDS} per participant. The other
participant is "${other}". An orchestrator invokes each participant in sequence, so
you are the only participant writing right now.

WHAT TO READ. Material added since your last turn starts at line ${from_line} of
${REL_DISCUSSION}. Read from that line to the end of the file. Read earlier lines
only when a specific point you are answering depends on them. Do not read the
whole file.

WHAT TO WRITE. Append your turn to the end of ${REL_DISCUSSION}. Write to no other
file in this turn. In particular do not write to ${REL_SUMMARY}; a separate closing
turn produces the summary.

Every paragraph you append starts with [${me}, ${TODAY}] followed by a confidence tag
of [Certain], [Likely], or [Guessing].

If a closure condition in DISCUSSION-PROMPT.md holds, append exactly one line and
nothing else: [${me}, ${TODAY}] [CLOSE] followed by the condition that ended the
discussion.
EOF
}

build_open_prompt() {
  local agent="$1" me
  me="$(display_name "${agent}")"

  cat <<EOF
You are opening a written discussion as "${me}". Today is ${TODAY}.

Subject: ${SUBJECT}

Create ${REL_DISCUSSION}. Follow DISCUSSION-PROMPT.md for file handling, turn
taking, and response rules, and instructions/written_language_instructions.md for
writing standards.

Write your name, model, and the subject on the first line of the file. Then write
an opening contribution: your position on the subject and the questions you want
the other participant to answer.

TURN BUDGET. The discussion runs for at most ${ROUNDS} turns per participant. This
is the opening turn. An orchestrator invokes each participant in sequence.

Write to ${REL_DISCUSSION} only. Every paragraph starts with [${me}, ${TODAY}] and a
confidence tag of [Certain], [Likely], or [Guessing].
EOF
}

build_summary_prompt() {
  local agent="$1" from_line="$2" me
  me="$(display_name "${agent}")"

  cat <<EOF
You are closing a written discussion as "${me}". Today is ${TODAY}.

The discussion in ${REL_DISCUSSION} has ended. You are the participant designated to
write the summary, as the "Summary" section of DISCUSSION-PROMPT.md specifies.
Write it to ${REL_SUMMARY}. The other participant appends a review section
afterwards and does not write a competing summary.

Attribute every position to the participant that held it.

Read ${REL_DISCUSSION} from line ${from_line} to the end. Read earlier lines only where
a conclusion depends on them.

Apply instructions/written_language_instructions.md.
EOF
}

build_review_prompt() {
  local agent="$1" me
  me="$(display_name "${agent}")"

  cat <<EOF
You are reviewing a closing summary as "${me}". Today is ${TODAY}.

The other participant wrote the closing summary in ${REL_SUMMARY}. Read it, and read
the parts of ${REL_DISCUSSION} needed to check it.

Append one section to the end of ${REL_SUMMARY} titled "Review by ${me}", as the
"Summary" section of DISCUSSION-PROMPT.md specifies. State any position of yours
the summary misattributes, omits, or overstates. If the summary is accurate, say
so in one line and add nothing further. Do not rewrite the summary and do not
alter any existing line.

Every paragraph starts with [${me}, ${TODAY}] and a confidence tag. Apply
instructions/written_language_instructions.md.
EOF
}

# Both interfaces write the discussion through file tools, so standard output
# carries only the machine-readable transcript. It goes to the log rather than
# the console, and diagnostics go beside it.
# Arguments: agent, prompt, log path
# Returns: the agent's exit status
run_agent() {
  local agent="$1" prompt="$2" log="$3" status=0
  local -a command_line

  if ((DRY_RUN == 1)); then
    printf -- '----- DRY RUN: %s -----\n' "${agent}"
    printf '%s\n' "${prompt}"
    printf -- '---------------------------\n'
    return 0
  fi

  case "${agent}" in
    claude)
      command_line=(
        claude -p "${prompt}"
        --model "${CLAUDE_MODEL}"
        --permission-mode acceptEdits
        --add-dir "${REPO}"
        --output-format json
      )
      ;;
    copilot)
      command_line=(
        copilot -p "${prompt}"
        --model "${COPILOT_MODEL}"
        --allow-all-tools
        --allow-all-urls
        --no-color
        --log-level error
        --output-format json
        -C "${REPO}"
      )
      ;;
    *)
      err "unknown agent: ${agent}"
      return 65
      ;;
  esac

  "${command_line[@]}" >"${log}" 2>"${log}.err" || status=$?

  if ((status != 0)); then
    err "$(display_name "${agent}") exited with status ${status}. Diagnostics:"
    tail -n 20 -- "${log}.err" >&2 || true
    return "${status}"
  fi
  return 0
}

# Prints the reason the discussion ended, and returns 0 when it did. The marker
# is matched with a builtin rather than a pipeline into grep, because pipefail
# reports a pipeline whose reader closes early as a failure.
turn_ended_discussion() {
  local before="$1" after="$2" appended
  if ((after <= before)); then
    printf 'no new lines appended\n'
    return 0
  fi
  appended="$(sed -n "$((before + 1)),\$p" -- "${DISCUSSION_FILE}")"
  if [[ ${appended} == *'[CLOSE]'* ]]; then
    printf '[CLOSE] marker appended\n'
    return 0
  fi
  return 1
}

# Runs one agent's turn and records it.
# Returns: TURN_CONTINUE, TURN_CLOSED, or the agent's non-zero exit status.
take_turn() {
  local agent="$1" round="$2"
  local prompt before after log reason from_line
  local started elapsed usage cost unit tin tout

  before="$(line_count)"
  from_line="$(resume_line "${agent}")"
  if [[ ! -f ${DISCUSSION_FILE} ]]; then
    prompt="$(build_open_prompt "${agent}")"
  else
    prompt="$(build_turn_prompt "${agent}" "${round}" "${from_line}")"
  fi
  log="${LOG_DIR}/${TOPIC}-r${round}-${agent}.json"

  printf '\n== Round %s: %s (from line %s) ==\n' \
    "${round}" "$(display_name "${agent}")" "${from_line}"

  started="$(date +%s)"
  # Checked explicitly: this function is called from a context where errexit is
  # suppressed, so an agent failure would otherwise be recorded as a turn.
  if ! run_agent "${agent}" "${prompt}" "${log}"; then
    return 69
  fi

  ((DRY_RUN == 0)) || return "${TURN_CONTINUE}"

  elapsed=$(($(date +%s) - started))
  after="$(line_count)"
  usage="$(extract_usage "${agent}" "${log}")"
  IFS=$'\t' read -r cost unit tin tout <<<"${usage}"
  record_turn "${round}" "${agent}" "${before}" "${after}" "${elapsed}" \
    "${cost}" "${unit}" "${tin}" "${tout}"
  printf -- '-- %s lines, %ss, cost %s %s, tokens in %s out %s --\n' \
    "$((after - before))" "${elapsed}" "${cost}" "${unit}" "${tin}" "${tout}"
  commit_turn "${agent}" "round ${round}"

  if reason="$(turn_ended_discussion "${before}" "${after}")"; then
    printf '== Discussion closed: %s ==\n' "${reason}"
    return "${TURN_CLOSED}"
  fi
  return "${TURN_CONTINUE}"
}

# The summary and review turns write to the summary file, so they are measured
# but not counted against the discussion record's line counts.
# Arguments: agent, phase name, prompt, commit label
closing_turn() {
  local agent="$1" phase="$2" prompt="$3" label="$4"
  local log started elapsed cost unit tin tout

  log="${LOG_DIR}/${TOPIC}-${phase}-${agent}.json"
  started="$(date +%s)"
  run_agent "${agent}" "${prompt}" "${log}"
  elapsed=$(($(date +%s) - started))
  IFS=$'\t' read -r cost unit tin tout <<<"$(extract_usage "${agent}" "${log}")"
  record_turn "${phase}" "${agent}" - - "${elapsed}" "${cost}" "${unit}" \
    "${tin}" "${tout}"
  printf -- '-- %ss, cost %s %s, tokens in %s out %s --\n' \
    "${elapsed}" "${cost}" "${unit}" "${tin}" "${tout}"
  commit_turn "${agent}" "${label}"
}

# Per-agent totals. Costs are summed within a unit and never across units,
# because United States dollars and Copilot AI units are not convertible here.
usage_report() {
  [[ -s ${STATE_FILE} ]] || return 0
  printf '\nUsage by participant:\n'
  LC_ALL=C awk -F'\t' '
    $1 == 0 { next }
    {
      turns[$2]++
      secs[$2] += $5
      if ($6 != "-") { cost[$2] += $6; unit[$2] = $7 }
      if ($8 != "-") { tin[$2] += $8 }
      if ($9 != "-") { tout[$2] += $9 }
    }
    END {
      for (a in turns)
        printf "  %-8s %2d turns  %5ds  %.4f %s  tokens in %s out %s\n",
          a, turns[a], secs[a], cost[a],
          (unit[a] == "" ? "-" : unit[a]),
          (tin[a] ? tin[a] : "-"), (tout[a] ? tout[a] : "-")
    }' "${STATE_FILE}" | LC_ALL=C sort
}

# A discussion written before this script existed has no recorded turns. Seed
# both agents near the end of the record so the first orchestrated turn does not
# read a large file from line 1.
seed_resume_point() {
  local total seed
  [[ ! -f ${STATE_FILE} && -f ${DISCUSSION_FILE} ]] || return 0
  ((TAIL > 0)) || return 0

  total="$(line_count)"
  seed=$((total - TAIL))
  ((seed > 0)) || return 0

  record_turn 0 claude "${seed}" "${seed}" 0
  record_turn 0 copilot "${seed}" "${seed}" 0
  printf 'Seeded resume point at line %s of %s (--tail %s).\n' \
    "$((seed + 1))" "${total}" "${TAIL}"
}

run_rounds() {
  local loop_rounds round agent status closed=0
  local commits='enabled'

  # A dry run prints one round of prompts. The budget stated inside them stays
  # ROUNDS, so the prompts match what a real run would say.
  loop_rounds="${ROUNDS}"
  if ((DRY_RUN == 1)); then
    loop_rounds=1
  fi

  ((COMMIT == 1)) || commits='disabled'
  printf 'Topic:      %s\n' "${TOPIC}"
  printf 'Record:     %s\n' "${REL_DISCUSSION}"
  printf 'Order:      %s then %s\n' \
    "$(display_name "${FIRST}")" "$(display_name "${SECOND}")"
  printf 'Rounds:     %s\n' "${ROUNDS}"
  printf 'Closer:     %s\n' "$(display_name "${CLOSER}")"
  printf 'Commits:    %s\n' "${commits}"

  for ((round = 1; round <= loop_rounds; round++)); do
    for agent in "${FIRST}" "${SECOND}"; do
      status=0
      take_turn "${agent}" "${round}" || status=$?
      case "${status}" in
        "${TURN_CONTINUE}") ;;
        "${TURN_CLOSED}")
          closed=1
          break 2
          ;;
        # run_agent has already printed the agent's diagnostics. Exiting here
        # rather than returning the status keeps the ERR trap from reporting a
        # failure that is already on stderr.
        *) die "${status}" "$(display_name "${agent}") failed in round ${round}" ;;
      esac
    done
  done

  ((closed == 1)) || printf '== Round cap reached ==\n'
  return 0
}

run_closing_phase() {
  local reviewer

  reviewer="$(other_agent "${CLOSER}")"

  printf '\n== Summary: %s ==\n' "$(display_name "${CLOSER}")"
  closing_turn "${CLOSER}" summary \
    "$(build_summary_prompt "${CLOSER}" "$(resume_line "${CLOSER}")")" \
    'closing summary'

  printf '\n== Summary review: %s ==\n' "$(display_name "${reviewer}")"
  closing_turn "${reviewer}" review "$(build_review_prompt "${reviewer}")" \
    'summary review'

  printf '\nDone. Record: %s\n' "${REL_DISCUSSION}"
  printf '      Summary: %s\n' "${REL_SUMMARY}"
  printf '      Turn log: %s\n' "${STATE_FILE#"${REPO}"/}"
  usage_report
}

main() {
  parse_args "$@"
  validate_config
  check_dependencies
  prepare_paths
  seed_resume_point
  run_rounds

  if ((DRY_RUN == 1)); then
    printf '\nDry run complete. No agent was invoked.\n'
    return 0
  fi

  run_closing_phase
}

main "$@"
