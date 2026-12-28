# Tab completion through fzf. Source this file after compinit and `fzf --zsh`.
source ${${(%):-%x}:A:h}/capture.zsh
source ${${(%):-%x}:A:h}/pick.zsh

# First pass: collect the candidates and insert nothing.
_fzfc_collect() {
    functions[compadd]=$functions[_fzfc_compadd]
    {
        _main_complete
    } always {
        unfunction compadd 2>/dev/null
    }
    compstate[insert]=
    compstate[list]=
}

# Second pass: add only the chosen candidates, so that zsh inserts them.
_fzfc_insert() {
    local n id
    local -a opts state
    for n in $_fzfc_chosen; do
        id=$_fzfc_ids[n]
        opts=("${(@Q)${(z)_fzfc_opts[id]}}")
        state=("${(@Q)${(z)_fzfc_states[id]}}")
        IPREFIX=$state[1] PREFIX=$state[2] SUFFIX=$state[3] ISUFFIX=$state[4]
        builtin compadd "${opts[@]}" -Q -- "$_fzfc_words[n]"
    done

    compstate[list]=
    if (( $#_fzfc_chosen == 1 )); then
        compstate[insert]=1
        [[ $RBUFFER == ' '* ]] || compstate[insert]+=' '
    else
        compstate[insert]=all
    fi
}

fzf-complete() {
    # fzf's own `**<Tab>` completion keeps working.
    if [[ $LBUFFER == *'**' ]] && (( ${+widgets[fzf-completion]} )); then
        zle fzf-completion
        return
    fi

    _fzfc_reset
    zle _fzfc-collect
    if (( $#_fzfc_words )); then
        local -a reply _fzfc_chosen
        if _fzfc_pick; then
            _fzfc_chosen=($reply)
            zle _fzfc-insert
        fi
    fi
    zle redisplay
}

zle -C _fzfc-collect complete-word _fzfc_collect
zle -C _fzfc-insert complete-word _fzfc_insert
zle -N fzf-complete
bindkey -M emacs '^I' fzf-complete
bindkey -M viins '^I' fzf-complete
