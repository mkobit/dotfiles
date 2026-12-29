# Uses the bundled BuildKit frontend (no external # syntax= pull) and the AWS Public ECR
# Debian mirror to avoid anonymous Docker Hub pull rate limits without registry credentials.
# Build with a tracked source archive, then copy /sandbox into a repository image.

FROM public.ecr.aws/docker/library/debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c AS base

ARG SANDBOX_UID=1000
ARG SANDBOX_GID=1000

ENV DEBIAN_FRONTEND=noninteractive \
    HOME=/sandbox \
    TMPDIR=/tmp \
    PATH="/sandbox/.local/bin:/sandbox/.local/bin/dotfiles:${PATH}" \
    AGY_CLI_DISABLE_AUTO_UPDATE=true \
    GIT_CONFIG_GLOBAL=/sandbox/.config/ai-policy/git/sandbox.gitconfig

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        git \
        openssh-client \
        python3 \
        xz-utils \
        zsh \
    && rm -rf /var/lib/apt/lists/*

FROM base AS builder

ARG TARGETARCH
# Only the final `sha256sum -c` stage of the pipe can fail the checksum.
RUN case "$TARGETARCH" in \
        amd64) checksum=1b98a567f726f41540414aea4caf912699d53e248b29ccf8369cf553657b2374 ;; \
        arm64) checksum=bf89495d1aab5e4fa0fc1ba9457837b34ee8dec9b787570f2de3e1c12a5835a5 ;; \
        *) exit 1 ;; \
    esac \
    && curl --retry 5 -fsSL -o /tmp/chezmoi.tar.gz \
        https://github.com/twpayne/chezmoi/releases/download/v2.74.0/chezmoi_2.74.0_linux_${TARGETARCH}.tar.gz \
    && echo "${checksum}  /tmp/chezmoi.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/chezmoi.tar.gz -C /usr/local/bin chezmoi \
    && rm /tmp/chezmoi.tar.gz

RUN --mount=type=bind,target=/tmp/dotfiles,readonly --mount=type=cache,id=openshell-chezmoi,target=/tmp/chezmoi-cache mkdir -p /sandbox/.local/bin && chezmoi apply \
        --no-tty \
        --source /tmp/dotfiles \
        --config /tmp/dotfiles/src/openshell/images/shared/sandbox-chezmoi.toml \
        --destination /sandbox \
        --cache /tmp/chezmoi-cache \
        --persistent-state /tmp/chezmoi-state.boltdb \
    && rm -f /sandbox/.claude.json \
    && install -d -m 0700 /sandbox/.codex-dispatch \
    && chown -R "${SANDBOX_UID}:${SANDBOX_GID}" /sandbox

# This stage reads only the two files with the version pins, so other dotfiles changes reuse its layer.
# The path is in /usr because the guest policies make /usr readable.
FROM base AS python
ARG TARGETARCH
RUN --mount=type=bind,source=.mise/mise.lock,target=/tmp/pins/mise.lock \
    --mount=type=bind,source=src/chezmoi/.chezmoidata/mise_global_tools.toml,target=/tmp/pins/tools.toml <<'EOF'
set -eu
cat >/tmp/pins.py <<'PY'
import sys
import tomllib
from pathlib import Path

pins = Path("/tmp/pins")
platform = {"amd64": "platforms.linux-x64", "arm64": "platforms.linux-arm64"}[sys.argv[1]]
uv = tomllib.loads((pins / "mise.lock").read_text())["tools"]["uv"][0][platform]
python = tomllib.loads((pins / "tools.toml").read_text())["mise"]["global_tools"]["python"]
print(uv["url"], uv["checksum"].removeprefix("sha256:"), python["version"])
PY
pins=$(python3 /tmp/pins.py "$TARGETARCH")
read -r url checksum version <<PINS
$pins
PINS
curl --retry 5 -fsSL -o /tmp/uv.tar.gz "$url"
echo "$checksum  /tmp/uv.tar.gz" | sha256sum -c -
tar -xzf /tmp/uv.tar.gz -C /tmp --strip-components=1
/tmp/uv python install --no-cache --no-bin --install-dir /usr/local/share/uv/python "$version"
EOF

FROM base AS shared
COPY --from=python /usr/local/share/uv /usr/local/share/uv
COPY --from=builder /usr/local/bin/chezmoi /usr/local/bin/chezmoi
COPY --from=builder --chown=${SANDBOX_UID}:${SANDBOX_GID} /sandbox /sandbox
WORKDIR /sandbox

FROM shared AS default
