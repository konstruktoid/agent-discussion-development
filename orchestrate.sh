#!/usr/bin/env bash
#
# Turn-taking orchestrator for file-based agent discussions.
#
# Invokes two participants alternately against one Markdown discussion record.
# Exactly one participant runs at a time, so concurrent writes cannot occur.
#
# A participant is a slot: an identity in the record, independent of the
# interface that speaks for it and the model behind that interface. Two slots
# may share an interface, which is what lets one model argue against itself.
# See ORCHESTRATION.md for design notes and limits.

set -Eeuo pipefail
shopt -s inherit_errexit # Bash 4.4 or later

readonly PROGNAME="${0##*/}"

# A discussion slug becomes a filename, so it may not contain a path separator
# and may not be a traversal component. Length is bounded so the resulting path
# stays well inside any filesystem limit.
readonly TOPIC_PATTERN='^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$'
readonly COUNT_PATTERN='^[0-9]+$'

# A slot id reaches a log filename and column 2 of the state file, so it is held
# to the topic rules and kept short. A model reaches an agent's argument vector.
# A display name reaches a prompt and a commit message subject, so it may not
# carry a control character, but is otherwise free text.
readonly SLOT_ID_PATTERN='^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$'
readonly MODEL_PATTERN='^[A-Za-z0-9][A-Za-z0-9._:/-]{0,63}$'
readonly NAME_PATTERN='^[^[:cntrl:]]{1,64}$'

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
FIRST=''
SECOND=''
CLOSER=''
COMMIT=1
DRY_RUN=0
TAIL=300
CLAUDE_MODEL="${CLAUDE_MODEL:-opus}"
COPILOT_MODEL="${COPILOT_MODEL:-auto}"

# The participant slots, in the order they were declared. SLOT_ORDER holds the
# ids; the three maps hold each slot's interface, model, and display name.
# Keyed by slot id, which is validated against SLOT_ID_PATTERN before use.
declare -a SLOT_ORDER=()
declare -A SLOT_AGENT=()
declare -A SLOT_MODEL=()
declare -A SLOT_NAME=()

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

# Unquoted delimiter: the model defaults are shown as they are configured, so
# the reader sees the values this invocation would use rather than a fixed word.
usage() {
  cat <<EOF
Usage: ./orchestrate.sh --topic <slug> [options]

Required:
  --topic <slug>        Discussion file slug. Uses discussions/<slug>.md.

Options:
  --subject <text>      Subject statement for a new discussion. Required when
                        the discussion file does not yet exist.
  --rounds <n>          Maximum rounds. One round is one turn per participant.
                        Default 6.
  --first <slot>        Slot that opens. Default: the first slot declared.
  --closer <slot>       Slot that writes the summary. Default: the slot that
                        did not open.
  --tail <n>            When resuming a discussion that has no recorded turns,
                        start both participants this many lines from the end
                        instead of at line 1. Default 300. Use 0 to read from
                        the start.
  --no-commit           Do not create a git commit after each turn.
  --dry-run             Print the prompts and the invocation plan without
                        calling either agent.
  -h, --help            Show this message.

Participant slots:
  --slot <id>           Declare a participant. Give it exactly twice, or omit
                        it entirely for the default pair. The id identifies the
                        slot in the state file, the log filenames, --first, and
                        --closer. The three options below modify the most
                        recently declared slot.
  --agent <interface>   Interface that speaks for the slot: claude or copilot.
                        Default: the slot id, when it is claude or copilot.
  --model <model>       Model for that interface. Default: CLAUDE_MODEL or
                        COPILOT_MODEL according to the interface.
  --name <text>         Display name used in the record, the prompts, and the
                        commit messages. Default: the interface's usual name
                        when the slot id names an interface, otherwise the id.

  A slot's identity, its interface, and its model are independent, so one
  interface may occupy both slots. Two slots sharing an interface must still
  differ in id and in display name, or their turns are indistinguishable in the
  record and in the state file.

  Default pair, used when --slot is absent:
    --slot copilot --agent copilot --model ${COPILOT_MODEL} --name Copilot
    --slot claude  --agent claude  --model ${CLAUDE_MODEL} --name "Claude Code"

  One model in both slots:
    --slot claude-a --agent claude --name "Claude A" \\
    --slot claude-b --agent claude --name "Claude B"

Environment:
  CLAUDE_MODEL          Default model for slots on the claude interface.
                        Currently ${CLAUDE_MODEL}.
  COPILOT_MODEL         Default model for slots on the copilot interface.
                        Currently ${COPILOT_MODEL}.

Termination:
  The run stops at the round cap, when a participant appends a [CLOSE] line, or
  when a participant appends nothing. A summary phase then runs unless the run
  was stopped by a signal.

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

# Registers a slot id and creates its map entries. The id is validated here
# rather than in validate_config, because it becomes an associative array key
# the moment it is accepted.
# Globals: writes SLOT_ORDER, SLOT_AGENT, SLOT_MODEL, SLOT_NAME
# Arguments: slot id
declare_slot() {
  local id="$1"
  [[ ${id} =~ ${SLOT_ID_PATTERN} ]] || die 65 "invalid --slot id: ${id}"
  [[ ${id} != *..* ]] || die 65 "invalid --slot id: ${id}"
  [[ -z ${SLOT_AGENT[${id}]+set} ]] || die 65 "--slot ${id} declared twice"
  ((${#SLOT_ORDER[@]} < 2)) || die 65 'at most two --slot options are supported'

  SLOT_ORDER+=("${id}")
  # Empty means "not given". apply_slot_defaults fills each one in.
  SLOT_AGENT["${id}"]=''
  SLOT_MODEL["${id}"]=''
  SLOT_NAME["${id}"]=''
}

# Supplies the default pair when no slot was declared, then fills in the fields
# each declared slot left unset. A slot whose id is not an interface name must
# state its interface: guessing one would silently run the wrong binary.
# Globals: reads SLOT_ORDER, writes SLOT_AGENT, SLOT_MODEL, SLOT_NAME
apply_slot_defaults() {
  local id

  if ((${#SLOT_ORDER[@]} == 0)); then
    declare_slot copilot
    declare_slot claude
  fi

  for id in "${SLOT_ORDER[@]}"; do
    if [[ -z ${SLOT_AGENT[${id}]} ]]; then
      case "${id}" in
        claude | copilot) SLOT_AGENT["${id}"]="${id}" ;;
        *) die 65 "--slot ${id} needs --agent claude or --agent copilot" ;;
      esac
    fi
    if [[ -z ${SLOT_MODEL[${id}]} ]]; then
      case "${SLOT_AGENT[${id}]}" in
        claude) SLOT_MODEL["${id}"]="${CLAUDE_MODEL}" ;;
        copilot) SLOT_MODEL["${id}"]="${COPILOT_MODEL}" ;;
      esac
    fi
    if [[ -z ${SLOT_NAME[${id}]} ]]; then
      case "${id}" in
        claude) SLOT_NAME["${id}"]='Claude Code' ;;
        copilot) SLOT_NAME["${id}"]='Copilot' ;;
        *) SLOT_NAME["${id}"]="${id}" ;;
      esac
    fi
  done
}

# Writes the configuration globals. Rejects an unknown option rather than
# ignoring it, so a typo does not silently run with a default.
#
# --agent, --model, and --name modify the slot named by the most recent --slot.
# The parser therefore carries that id forward, and rejects the three when no
# slot has been declared rather than attaching them to a slot chosen by default.
parse_args() {
  local slot=''
  while (($# > 0)); do
    case "$1" in
      --topic)
        require_value "$1" $#
        TOPIC="$2"
        shift 2
        ;;
      --slot)
        require_value "$1" $#
        declare_slot "$2"
        slot="$2"
        shift 2
        ;;
      --agent)
        require_value "$1" $#
        [[ -n ${slot} ]] || die 64 '--agent must follow a --slot'
        SLOT_AGENT["${slot}"]="$2"
        shift 2
        ;;
      --model)
        require_value "$1" $#
        [[ -n ${slot} ]] || die 64 '--model must follow a --slot'
        SLOT_MODEL["${slot}"]="$2"
        shift 2
        ;;
      --name)
        require_value "$1" $#
        [[ -n ${slot} ]] || die 64 '--name must follow a --slot'
        SLOT_NAME["${slot}"]="$2"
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

  apply_slot_defaults
  validate_slots

  # Ordering is by declaration unless --first names the other slot.
  FIRST="${FIRST:-${SLOT_ORDER[0]}}"
  slot_exists "${FIRST}" || die 65 "--first is not a declared slot: ${FIRST}"
  SECOND="$(other_slot "${FIRST}")"

  [[ -n ${CLOSER} ]] || CLOSER="${SECOND}"
  slot_exists "${CLOSER}" || die 65 "--closer is not a declared slot: ${CLOSER}"
}

# Checks every slot field that reaches a filename, an argument vector, a prompt,
# or a commit message. Two slots may share an interface and a model, but not an
# id or a display name: the record and the state file identify a turn by those
# two alone, so a collision makes the participants indistinguishable.
# Globals: reads SLOT_ORDER, SLOT_AGENT, SLOT_MODEL, SLOT_NAME
validate_slots() {
  local id

  ((${#SLOT_ORDER[@]} == 2)) ||
    die 65 "exactly two slots are required, ${#SLOT_ORDER[@]} declared"

  for id in "${SLOT_ORDER[@]}"; do
    case "${SLOT_AGENT[${id}]}" in
      claude | copilot) ;;
      *) die 65 "--agent for slot ${id} must be claude or copilot" ;;
    esac
    [[ ${SLOT_MODEL[${id}]} =~ ${MODEL_PATTERN} ]] ||
      die 65 "invalid --model for slot ${id}: ${SLOT_MODEL[${id}]}"
    # The value is deliberately not echoed. It failed because it holds a control
    # character, and printing it back would break the diagnostic across lines.
    [[ ${SLOT_NAME[${id}]} =~ ${NAME_PATTERN} ]] ||
      die 65 "invalid --name for slot ${id}: empty, over 64 characters, or holding a control character"
  done

  [[ ${SLOT_NAME[${SLOT_ORDER[0]}]} != "${SLOT_NAME[${SLOT_ORDER[1]}]}" ]] ||
    die 65 "both slots use the display name: ${SLOT_NAME[${SLOT_ORDER[0]}]}"
}

# PATH is deliberately not overridden. This script runs interactively from a
# working copy, and both agent CLIs are commonly installed under a user prefix
# that a fixed PATH would hide.
check_dependencies() {
  local command_name id
  local -a required=()

  # Only the interfaces the configured slots actually use. A run with both slots
  # on one interface must not fail for want of the other.
  if ((DRY_RUN == 0)); then
    for id in "${SLOT_ORDER[@]}"; do
      if [[ " ${required[*]-} " != *" ${SLOT_AGENT[${id}]} "* ]]; then
        required+=("${SLOT_AGENT[${id}]}")
      fi
    done
  fi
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

# Arguments: slot id. Returns 0 when the slot was declared.
slot_exists() {
  [[ -n ${SLOT_AGENT[${1}]+set} ]]
}

# Arguments: slot id. Writes the slot's display name to stdout.
display_name() {
  printf '%s\n' "${SLOT_NAME[${1}]}"
}

# Arguments: slot id. Writes the other slot's id to stdout.
other_slot() {
  if [[ ${1} == "${SLOT_ORDER[0]}" ]]; then
    printf '%s\n' "${SLOT_ORDER[1]}"
  else
    printf '%s\n' "${SLOT_ORDER[0]}"
  fi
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

# Line after which material is new to this slot. 1 if the slot has not spoken.
# Rows whose line counts are "-", written by the summary and review phases, are
# skipped: they say nothing about how far into the record the slot has read.
resume_line() {
  local slot="$1" last=0
  if [[ -f ${STATE_FILE} ]]; then
    last="$(awk -F'\t' -v a="${slot}" \
      '$2 == a && $4 ~ /^[0-9]+$/ { n = $4 } END { print n + 0 }' \
      "${STATE_FILE}")"
  fi
  printf '%s\n' "$((last + 1))"
}

# round, slot id, line before, line after, seconds, cost, cost unit, input
# tokens, output tokens. Unavailable quantities are recorded as "-" rather
# than 0. Column 2 is the slot id, not the interface: two slots on one interface
# must remain distinguishable here, and resume_line matches on this column.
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
  local slot="$1" log="$2" out=''
  if ! command -v -- jq >/dev/null 2>&1 || [[ ! -s ${log} ]]; then
    printf -- '-\t-\t-\t-\n'
    return 0
  fi
  case "${SLOT_AGENT[${slot}]}" in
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
  local slot="$1" label="$2" rel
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
  git -C "${REPO}" commit -q -m "$(display_name "${slot}"): ${label} (${TOPIC})" ||
    err "git commit failed for ${label}"
  return 0
}

build_turn_prompt() {
  local slot="$1" round="$2" from_line="$3"
  local me other
  me="$(display_name "${slot}")"
  other="$(display_name "$(other_slot "${slot}")")"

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
  local slot="$1" me
  me="$(display_name "${slot}")"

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
  local slot="$1" from_line="$2" me
  me="$(display_name "${slot}")"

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
  local slot="$1" me
  me="$(display_name "${slot}")"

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
# Arguments: slot id, prompt, log path
# Returns: the agent's exit status
run_agent() {
  local slot="$1" prompt="$2" log="$3" status=0
  local agent model
  local -a command_line

  agent="${SLOT_AGENT[${slot}]}"
  model="${SLOT_MODEL[${slot}]}"

  if ((DRY_RUN == 1)); then
    printf -- '----- DRY RUN: %s (%s, %s) -----\n' "${slot}" "${agent}" "${model}"
    printf '%s\n' "${prompt}"
    printf -- '---------------------------\n'
    return 0
  fi

  case "${agent}" in
    claude)
      command_line=(
        claude -p "${prompt}"
        --model "${model}"
        --permission-mode acceptEdits
        --add-dir "${REPO}"
        --output-format json
      )
      ;;
    copilot)
      command_line=(
        copilot -p "${prompt}"
        --model "${model}"
        --allow-all-tools
        --allow-all-urls
        --no-color
        --log-level error
        --output-format json
        -C "${REPO}"
      )
      ;;
    *)
      err "unknown interface for slot ${slot}: ${agent}"
      return 65
      ;;
  esac

  "${command_line[@]}" >"${log}" 2>"${log}.err" || status=$?

  if ((status != 0)); then
    err "$(display_name "${slot}") exited with status ${status}. Diagnostics:"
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

# Runs one slot's turn and records it.
# Returns: TURN_CONTINUE, TURN_CLOSED, or the agent's non-zero exit status.
take_turn() {
  local slot="$1" round="$2"
  local prompt before after log reason from_line
  local started elapsed usage cost unit tin tout

  before="$(line_count)"
  from_line="$(resume_line "${slot}")"
  if [[ ! -f ${DISCUSSION_FILE} ]]; then
    prompt="$(build_open_prompt "${slot}")"
  else
    prompt="$(build_turn_prompt "${slot}" "${round}" "${from_line}")"
  fi
  # Keyed by slot rather than interface, so two slots on one interface do not
  # write over each other's transcript.
  log="${LOG_DIR}/${TOPIC}-r${round}-${slot}.json"

  printf '\n== Round %s: %s (from line %s) ==\n' \
    "${round}" "$(display_name "${slot}")" "${from_line}"

  started="$(date +%s)"
  # Checked explicitly: this function is called from a context where errexit is
  # suppressed, so an agent failure would otherwise be recorded as a turn.
  if ! run_agent "${slot}" "${prompt}" "${log}"; then
    return 69
  fi

  ((DRY_RUN == 0)) || return "${TURN_CONTINUE}"

  elapsed=$(($(date +%s) - started))
  after="$(line_count)"
  usage="$(extract_usage "${slot}" "${log}")"
  IFS=$'\t' read -r cost unit tin tout <<<"${usage}"
  record_turn "${round}" "${slot}" "${before}" "${after}" "${elapsed}" \
    "${cost}" "${unit}" "${tin}" "${tout}"
  printf -- '-- %s lines, %ss, cost %s %s, tokens in %s out %s --\n' \
    "$((after - before))" "${elapsed}" "${cost}" "${unit}" "${tin}" "${tout}"
  commit_turn "${slot}" "round ${round}"

  if reason="$(turn_ended_discussion "${before}" "${after}")"; then
    printf '== Discussion closed: %s ==\n' "${reason}"
    return "${TURN_CLOSED}"
  fi
  return "${TURN_CONTINUE}"
}

# The summary and review turns write to the summary file, so they are measured
# but not counted against the discussion record's line counts.
# Arguments: slot id, phase name, prompt, commit label
closing_turn() {
  local slot="$1" phase="$2" prompt="$3" label="$4"
  local log started elapsed cost unit tin tout

  log="${LOG_DIR}/${TOPIC}-${phase}-${slot}.json"
  started="$(date +%s)"
  run_agent "${slot}" "${prompt}" "${log}"
  elapsed=$(($(date +%s) - started))
  IFS=$'\t' read -r cost unit tin tout <<<"$(extract_usage "${slot}" "${log}")"
  record_turn "${phase}" "${slot}" - - "${elapsed}" "${cost}" "${unit}" \
    "${tin}" "${tout}"
  printf -- '-- %ss, cost %s %s, tokens in %s out %s --\n' \
    "${elapsed}" "${cost}" "${unit}" "${tin}" "${tout}"
  commit_turn "${slot}" "${label}"
}

# Per-slot totals. Costs are summed within a unit and never across units,
# because United States dollars and Copilot AI units are not convertible here.
# Two slots on one interface are reported separately: they are separate
# participants even when the same binary and model served both.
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
        printf "  %-12s %2d turns  %5ds  %.4f %s  tokens in %s out %s\n",
          a, turns[a], secs[a], cost[a],
          (unit[a] == "" ? "-" : unit[a]),
          (tin[a] ? tin[a] : "-"), (tout[a] ? tout[a] : "-")
    }' "${STATE_FILE}" | LC_ALL=C sort
}

# A discussion written before this script existed has no recorded turns. Seed
# both slots near the end of the record so the first orchestrated turn does not
# read a large file from line 1.
seed_resume_point() {
  local total seed slot
  [[ ! -f ${STATE_FILE} && -f ${DISCUSSION_FILE} ]] || return 0
  ((TAIL > 0)) || return 0

  total="$(line_count)"
  seed=$((total - TAIL))
  ((seed > 0)) || return 0

  for slot in "${SLOT_ORDER[@]}"; do
    record_turn 0 "${slot}" "${seed}" "${seed}" 0
  done
  printf 'Seeded resume point at line %s of %s (--tail %s).\n' \
    "$((seed + 1))" "${total}" "${TAIL}"
}

# Names each slot as configured. A run is not reproducible from the record
# alone, so the interface and model behind each participant are printed where
# the operator can see them next to the turns they produced.
print_plan() {
  local slot commits='enabled'

  ((COMMIT == 1)) || commits='disabled'
  printf 'Topic:      %s\n' "${TOPIC}"
  printf 'Record:     %s\n' "${REL_DISCUSSION}"
  printf 'Order:      %s then %s\n' \
    "$(display_name "${FIRST}")" "$(display_name "${SECOND}")"
  printf 'Rounds:     %s\n' "${ROUNDS}"
  printf 'Closer:     %s\n' "$(display_name "${CLOSER}")"
  printf 'Commits:    %s\n' "${commits}"
  for slot in "${SLOT_ORDER[@]}"; do
    printf 'Slot %-7s %s via %s (%s)\n' "${slot}" \
      "${SLOT_NAME[${slot}]}" "${SLOT_AGENT[${slot}]}" "${SLOT_MODEL[${slot}]}"
  done
}

run_rounds() {
  local loop_rounds round slot status closed=0

  # A dry run prints one round of prompts. The budget stated inside them stays
  # ROUNDS, so the prompts match what a real run would say.
  loop_rounds="${ROUNDS}"
  if ((DRY_RUN == 1)); then
    loop_rounds=1
  fi

  print_plan

  for ((round = 1; round <= loop_rounds; round++)); do
    for slot in "${FIRST}" "${SECOND}"; do
      status=0
      take_turn "${slot}" "${round}" || status=$?
      case "${status}" in
        "${TURN_CONTINUE}") ;;
        "${TURN_CLOSED}")
          closed=1
          break 2
          ;;
        # run_agent has already printed the agent's diagnostics. Exiting here
        # rather than returning the status keeps the ERR trap from reporting a
        # failure that is already on stderr.
        *) die "${status}" "$(display_name "${slot}") failed in round ${round}" ;;
      esac
    done
  done

  ((closed == 1)) || printf '== Round cap reached ==\n'
  return 0
}

run_closing_phase() {
  local reviewer

  reviewer="$(other_slot "${CLOSER}")"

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
