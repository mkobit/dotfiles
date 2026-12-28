# Tab completion through fzf, with modules that this repository owns.
if command -v fzf >/dev/null 2>&1; then
    {{- if eq .shell "zsh" }}
    source "{{ .chezmoi.destDir }}/.dotfiles/zsh/fzf_complete/widget.zsh"
    {{- else if eq .shell "bash" }}
    # shellcheck source=/dev/null
    source "{{ .chezmoi.destDir }}/.dotfiles/bash/fzf_complete.sh"
    {{- else }}
    {{- fail (printf "unsupported shell: %s" .shell) }}
    {{- end }}
fi
