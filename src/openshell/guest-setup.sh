# Prepare a clone of this repository in an OpenShell guest. Runs in the guest, from standard input:
#   openshell sandbox exec NAME --no-tty --no-login-shell -- sh -s ACTOR [BRANCH] <guest-setup.sh
# shellcheck shell=sh
set -eu

step() {
    started=$(date +%s)
    "$@" >/dev/null
    echo "setup: $(($(date +%s) - started))s: $*"
}

# The shell reads this whole function before it runs, so no command can consume the rest of the script.
main() {
    actor=$1
    branch=${2:-main}

    # /sandbox is read-only in the guest, so the home directory is in /tmp.
    # MISE_SHARED_INSTALL_DIRS lets mise use the tools that the image already contains.
    mkdir /tmp/home
    cat >/tmp/home/env <<EOF
export HOME=/tmp/home GIT_CONFIG_GLOBAL=/tmp/home/.gitconfig BEADS_ACTOR=$actor DO_NOT_TRACK=1
export MISE_SHARED_INSTALL_DIRS=/sandbox/.local/share/mise/installs
export PATH=/tmp/home/.local/share/mise/shims:/sandbox/.local/bin:$PATH
EOF
    # shellcheck disable=SC1091 # The file exists only in the guest.
    . /tmp/home/env

    git config --global user.name "$actor"
    git config --global user.email "$actor@localhost"
    git config --global url.https://github.com/.insteadOf ssh://git@github.com/
    git config --global credential.https://github.com.helper '!gh auth git-credential'

    step git clone -q -b "$branch" https://github.com/mkobit/dotfiles.git /tmp/home/repo
    cd /tmp/home/repo
    chmod 700 .beads
    mise trust
    step mise install
    # uv ignores links to Python folders. With a copy in a writable folder, uv can also download a different version.
    if [ -d /usr/local/share/uv/python ]; then
        mkdir -p /tmp/home/.local/share/uv
        step cp -R /usr/local/share/uv/python /tmp/home/.local/share/uv/
    fi
    step uv sync --frozen
    step bd bootstrap --yes
}

main "$@"
