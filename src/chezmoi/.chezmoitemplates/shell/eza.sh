{{- $chezmoiSourceDir := .chezmoi.sourceDir -}}
{{- $chezmoiTargetDir := .chezmoi.destDir -}}
{{- if ne (dig "local" "bin" "eza" "installation_method" "none" $) "none" -}}
# eza completions and aliases
if command -v eza >/dev/null 2>&1; then
    # eza aliases - modern ls replacement
    alias ls='eza --icons=auto --oneline --group-directories-first'
    alias ll='eza --icons=auto --long --group-directories-first --git'
    alias la='eza --icons=auto --long --all --group-directories-first --git'
    alias l='la'
    # tree and lt hide gitignored and generated entries; use treea to see them.
    alias tree='eza --icons=auto --tree --group-directories-first --git-ignore --ignore-glob="{{ includeTemplate "shell/ignored_globs" . }}"'
    alias lt='tree --level=2'
    alias treea='eza --icons=auto --tree --all --group-directories-first'

    {{- if eq $.shell "zsh" }}
    if (( ${+_comps[eza]} )); then
        compdef ls=eza
        compdef ll=eza
        compdef la=eza
        compdef l=eza
        compdef tree=eza
        compdef lt=eza
        compdef treea=eza
    fi
    {{- else if eq $.shell "bash" }}
    complete -F _eza -o bashdefault -o default ls
    complete -F _eza -o bashdefault -o default ll
    complete -F _eza -o bashdefault -o default la
    complete -F _eza -o bashdefault -o default l
    complete -F _eza -o bashdefault -o default tree
    complete -F _eza -o bashdefault -o default lt
    complete -F _eza -o bashdefault -o default treea
    {{- end }}
fi
{{- end }}
