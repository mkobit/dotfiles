# Shows the captured candidates in fzf.
# Sets `reply` to the chosen candidate numbers.
_fzfc_pick() {
    local -a lines
    local -A seen
    local i key
    for i in {1..$#_fzfc_words}; do
        key="$_fzfc_words[i]"$'\t'"$_fzfc_labels[i]"
        (( ${+seen[$key]} )) && continue
        seen[$key]=$i
        lines+=("$i"$'\t'"$_fzfc_paths[i]"$'\t'"$_fzfc_labels[i]")
    done

    if (( $#lines == 1 )); then
        reply=(${lines[1]%%$'\t'*})
        return 0
    fi

    local preview='if [ -d {2} ]; then eza -1 --icons=always --color=always --group-directories-first {2}
        elif [ -f {2} ]; then
            if command -v dotfiles-fzf-preview >/dev/null && command -v python3 >/dev/null; then
                dotfiles-fzf-preview -- {2}
            else
                bat -n --color=always -- {2}
            fi
        fi'
    local -a chosen
    chosen=("${(@f)$(print -rl -- "${lines[@]}" | fzf \
        --delimiter=$'\t' --with-nth=3.. --multi --tiebreak=begin \
        --bind=tab:down,btab:up,ctrl-space:toggle --preview="$preview")}")
    reply=(${chosen%%$'\t'*})
    (( $#reply ))
}
