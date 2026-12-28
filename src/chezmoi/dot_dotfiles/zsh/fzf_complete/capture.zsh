# Records the candidates that the zsh completion system offers.
# Each candidate keeps the compadd call that made it, so it can be inserted later.
typeset -ga _fzfc_words _fzfc_labels _fzfc_paths _fzfc_ids _fzfc_opts _fzfc_states

_fzfc_reset() {
    _fzfc_words=() _fzfc_labels=() _fzfc_paths=() _fzfc_ids=() _fzfc_opts=() _fzfc_states=()
}

# Stands in for compadd while candidates are collected.
_fzfc_compadd() {
    local -a opts prefix hidden_prefix descriptions is_file array_only skipped
    zparseopts -a opts P:=prefix p:=hidden_prefix d:=descriptions f=is_file \
        O:=array_only A:=array_only D:=array_only X+:=skipped x:=skipped J:=skipped V:=skipped \
        i: S: s: I: r: R: W: F: M+: E: q e Q n U C \
        a=skipped k=skipped l=skipped o::=skipped 1=skipped 2=skipped

    # A call that only fills arrays adds no candidates.
    if (( $#array_only )); then
        builtin compadd "$@"
        return
    fi

    local -a hits labels
    if (( $#descriptions )); then
        labels=("${(@P)${descriptions[2]:-${descriptions[1]#-d}}}")
    fi
    builtin compadd -A hits -D labels "$@"

    if (( $#hits )); then
        opts+=("${prefix[@]}" "${hidden_prefix[@]}" "${is_file[@]}")
        local -a state=("$IPREFIX" "$PREFIX" "$SUFFIX" "$ISUFFIX")
        _fzfc_opts+=("${(j: :)${(@qq)opts}}")
        _fzfc_states+=("${(j: :)${(@qq)state}}")

        # Do not use the (e) flag here: it would run code typed on the command line.
        local directory=
        if (( $#is_file )); then
            directory=${(Q):-$IPREFIX${hidden_prefix[2]}}
            directory=${directory/#\~\//$HOME/}
        fi

        local i label
        for i in {1..$#hits}; do
            label=${labels[i]:-$hits[i]}
            _fzfc_words+=("$hits[i]")
            _fzfc_labels+=("${label//[$'\n\t']/ }")
            _fzfc_paths+=("${is_file:+$directory${(Q)hits[i]}}")
            _fzfc_ids+=($#_fzfc_opts)
        done
    fi

    # The completion system needs the real call to count its matches.
    builtin compadd "$@"
}
