# FZF - Enhanced fuzzy finding and history search
#
# Key Bindings Provided:
#   Ctrl+R  - Fuzzy search command history
#   Alt+T   - Fuzzy find files/directories (inserts at cursor)
#   Alt+C   - Fuzzy find directories and preview archives
#   Tab     - Enhanced tab completion for files, processes, etc.
#
# Usage Examples:
#   # History search - type partial command parts in any order
#   <Ctrl+R> then type: "git co" (matches "git commit", "git checkout", etc.)
#
#   # File finder - insert file path at cursor
#   vim <Alt+T>  (fuzzy find and select file to edit)
#
#   # Directory navigation
#   <Alt+C>  (browse and cd to any subdirectory)
#
# See the fzf wiki for more: https://github.com/junegunn/fzf/wiki

# Check if we have fzf installed
if command -v fzf &> /dev/null; then
    FZF_BINARY="fzf"
else
    FZF_BINARY=""
fi

if [ -n "$FZF_BINARY" ]; then
    {{- if eq .shell "zsh" }}
    source <($FZF_BINARY --zsh)
    for keymap in emacs vicmd viins; do
        bindkey -M "$keymap" -r "^T"
        bindkey -M "$keymap" "\et" fzf-file-widget
    done
    unset keymap
    {{- else if eq .shell "bash" }}
    eval "$($FZF_BINARY --bash)"
    if [[ $- == *i* ]]; then
        for keymap in emacs-standard vi-command vi-insert; do
            bind -m "$keymap" -r "\C-t"
            bind -m "$keymap" -x '"\et": fzf-file-widget'
        done
        unset keymap
    fi
    {{- else }}
    {{- fail (printf "unsupported shell: %s" .shell) }}
    {{- end }}

    if [ -z "$FZF_DEFAULT_OPTS" ]; then
        export FZF_DEFAULT_OPTS="--height 40% --layout=reverse --border --inline-info --cycle"
    fi

    # Configure Alt+T (file/directory finder; uses FZF_CTRL_T_OPTS)
    if [ -z "$FZF_CTRL_T_OPTS" ]; then
        FZF_CTRL_T_OPTS="--walker-skip {{ includeTemplate "shell/ignored_globs" . | replace "|" "," }}"
        FZF_CTRL_T_OPTS="$FZF_CTRL_T_OPTS --bind 'ctrl-/:change-preview-window(down|hidden|)'"
        FZF_CTRL_T_OPTS="$FZF_CTRL_T_OPTS --preview2 'git log -n 10 --oneline --color=always -- {}'"
        FZF_CTRL_T_OPTS="$FZF_CTRL_T_OPTS --preview2-window '30%,hidden'"
        FZF_CTRL_T_OPTS="$FZF_CTRL_T_OPTS --bind 'alt-/:toggle-preview2'"

        # Preview files with bat or cat, and directories with eza or ls
        if command -v bat &> /dev/null; then
            fzf_file_preview="bat -n --color=always {}"
        else
            fzf_file_preview="cat {}"
        fi
        if command -v eza &> /dev/null; then
            fzf_dir_preview='eza --icons=always --tree --level=3 --color=always --group-directories-first --git-ignore --ignore-glob="{{ includeTemplate "shell/ignored_globs" . }}" {}'
        else
            fzf_dir_preview="ls -la {}"
        fi
        FZF_CTRL_T_OPTS="$FZF_CTRL_T_OPTS --preview 'if [ -d {} ]; then $fzf_dir_preview; else $fzf_file_preview; fi'"
        unset fzf_file_preview fzf_dir_preview

        export FZF_CTRL_T_OPTS
    fi

    # Configure Alt+C (directory navigation and archive previews)
    if [ -z "$FZF_ALT_C_OPTS" ]; then
        FZF_ALT_C_OPTS="--walker-skip {{ includeTemplate "shell/ignored_globs" . | replace "|" "," }}"

        if command -v eza &> /dev/null; then
            fzf_cd_dir_preview='eza --icons=always --tree --level=3 --color=always --group-directories-first --git-ignore --ignore-glob="{{ includeTemplate "shell/ignored_globs" . }}" -- {}'
        else
            fzf_cd_dir_preview="ls -la -- {}"
        fi

        fzf_cd_file_preview=""
        if command -v file &> /dev/null; then
            FZF_ALT_C_OPTS="$FZF_ALT_C_OPTS --walker=dir,file,follow,hidden"
            FZF_ALT_C_OPTS="$FZF_ALT_C_OPTS --header 'Enter changes directory. Files are for preview.'"
            FZF_ALT_C_OPTS="$FZF_ALT_C_OPTS --bind 'enter:transform(if [ -d {} ]; then echo accept; fi)'"
            fzf_cd_file_preview='elif [ -f {} ]; then
                (
                    archive={}
                    case "$archive" in -*) archive="./$archive" ;; esac
                    case "$archive" in
                        *.zip|*.tar|*.tar.*|*.gz)
                            if command -v batpipe >/dev/null && command -v unzip >/dev/null; then
                                NO_COLOR=1 batpipe "$archive" && exit 0
                            fi ;;
                    esac
                    case "$(file -bL --mime-type -- "$archive")" in
                        application/x-tar) tar -tf "$archive" ;;
                        application/gzip|application/x-gzip)
                            if [ "$(file -bLZ --mime-type -- "$archive")" = application/x-tar ]; then tar -tf "$archive"; else file -bL -- "$archive"; fi ;;
                        application/zip|application/x-zip|application/java-archive)
                            python3 -m zipfile --list="$archive" || file -bL -- "$archive" ;;
                        *) file -bL -- "$archive" ;;
                    esac
                ) 2>/dev/null | head -n 200 | head -c 32768 | LC_ALL=C tr -d "\\000-\\010\\013-\\037\\177";'
        fi
        FZF_ALT_C_OPTS="$FZF_ALT_C_OPTS --preview 'if [ -d {} ]; then $fzf_cd_dir_preview; $fzf_cd_file_preview fi'"
        unset fzf_cd_dir_preview fzf_cd_file_preview
        export FZF_ALT_C_OPTS
    fi
elif [[ -o interactive ]]; then
    if [ -z "$FZF_INSTALL_HINT_SHOWN" ]; then
        echo -e "\033[1;33m⚠️  fzf not found\033[0m - install for enhanced history search and fuzzy finding:"
        echo -e "  \033[1;34mMore info:\033[0m https://github.com/junegunn/fzf#installation"
        export FZF_INSTALL_HINT_SHOWN=1
    fi
fi
