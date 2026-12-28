# shellcheck shell=bash
# Tab completion through fzf for bash 4 and later. Candidates come from the
# programmable completion that bash already has.

# Loads the completion for a command and fills COMPREPLY.
_fzfc_candidates() {
    local command=$1 current=$2 previous=$3 spec function
    COMPREPLY=()
    if ((COMP_CWORD == 0)); then
        mapfile -t COMPREPLY < <(compgen -c -- "$current")
        return
    fi

    if [[ $current == \$* && $current != */* ]]; then
        mapfile -t COMPREPLY < <(compgen -v -P '$' -- "${current#\$}")
        return
    fi

    if ! complete -p "$command" &>/dev/null; then
        if declare -F _completion_loader >/dev/null; then
            _completion_loader "$command"
        elif declare -F __load_completion >/dev/null; then
            __load_completion "$command"
        fi
    fi

    spec=$(complete -p "$command" 2>/dev/null)
    if [[ $spec =~ \ -F\ ([^ ]+) ]]; then
        function=${BASH_REMATCH[1]}
        "$function" "$command" "$current" "$previous" 2>/dev/null
    elif [[ -n $spec ]]; then
        spec=${spec#complete }
        spec=${spec% *}
        # The spec is the output of `complete -p`, which quotes it for reuse.
        eval "mapfile -t COMPREPLY < <(compgen $spec -- \"\$current\")"
    fi

    if ((${#COMPREPLY[@]} == 0)); then
        mapfile -t COMPREPLY < <(compgen -f -- "$current")
    fi
}

_fzfc_complete() {
    local line=${READLINE_LINE:0:READLINE_POINT}
    local COMP_LINE=$READLINE_LINE COMP_POINT=$READLINE_POINT COMP_TYPE=9 COMP_KEY=9
    local -a COMP_WORDS COMPREPLY
    local COMP_CWORD current='' previous='' prefix
    # Complete the last command of a pipeline or list. A quoted separator also splits.
    local command_line=${line##*[;|&]}
    command_line=${command_line#"${command_line%%[![:space:]]*}"}

    # Without -r, an escaped space stays inside its word.
    # shellcheck disable=SC2162
    read -a COMP_WORDS <<<"$command_line"
    if [[ -z $command_line || $command_line == *' ' ]]; then
        COMP_WORDS+=('')
    fi
    COMP_CWORD=$((${#COMP_WORDS[@]} - 1))
    current=${COMP_WORDS[COMP_CWORD]}
    ((COMP_CWORD > 0)) && previous=${COMP_WORDS[COMP_CWORD - 1]}
    # The text on the line, with its quotes, which the result replaces.
    local typed='' last_word='(([^[:space:]\\"'\'']|\\.|"[^"]*"?|'\''[^'\'']*'\''?)*)$'
    [[ $line =~ $last_word ]] && typed=${BASH_REMATCH[1]}

    _fzfc_candidates "${COMP_WORDS[0]}" "$current" "$previous"
    ((${#COMPREPLY[@]})) || return

    local -a choices
    mapfile -t COMPREPLY < <(printf '%s\n' "${COMPREPLY[@]}" | awk '!seen[$0]++')
    if ((${#COMPREPLY[@]} == 1)); then
        choices=("${COMPREPLY[0]}")
    else
        mapfile -t choices < <(printf '%s\n' "${COMPREPLY[@]}" |
            fzf --multi --tiebreak=begin --bind=tab:down,btab:up,ctrl-space:toggle)
    fi
    ((${#choices[@]})) || return

    # Some completions return only the part after `=` or `:`.
    prefix=''
    if [[ $current == *[=:]* && ${choices[0]} != "$current"* ]]; then
        prefix=${current%"${current##*[=:]}"}
    fi

    local choice word insert=''
    for choice in "${choices[@]}"; do
        choice=${choice% }
        word=$prefix$choice
        if [[ -e ${word/#\~/$HOME} ]]; then
            [[ $word == '~'* ]] && word="~$(printf '%q' "${word#\~}")" || word=$(printf '%q' "$word")
            [[ -d ${prefix}${choice/#\~/$HOME} ]] && word=${word%/}/
        fi
        insert+=$word
        [[ $word == *[/=] ]] || insert+=' '
    done

    local head=${line%"$typed"} tail=${READLINE_LINE:READLINE_POINT}
    [[ $insert == *' ' && $tail == ' '* ]] && insert=${insert% }
    READLINE_LINE=$head$insert$tail
    READLINE_POINT=$((${#head} + ${#insert}))
}

if ((BASH_VERSINFO[0] >= 4)) && [[ $- == *i* ]]; then
    bind -x '"\t": _fzfc_complete'
fi
