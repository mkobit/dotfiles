FROM ghcr.io/astral-sh/uv:0.12.10@sha256:2bb3ebca0a796a155094a27773d290c4b074572e6107f171d88d086682fd2500 AS uv
FROM ghcr.io/renovatebot/renovate:45.47.1-full@sha256:adc4db0afa714b44410c844336a65b73473bde5ebc57f74671298c4d73009640

USER root
WORKDIR /opt/bin-updater
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_NO_BUILD=1 \
    UV_EXCLUDE_NEWER=7d \
    UV_PYTHON_INSTALL_DIR=/opt/bin-updater/python \
    RENOVATE_BINARY_SOURCE=global \
    RENOVATE_AUTOMERGE=false

COPY pyproject.toml uv.lock ./
COPY src/python/ src/python/
RUN uv sync --frozen --no-dev --package bin-updater --python 3.14.7 --no-install-workspace \
    && printf "%s\n" /opt/bin-updater/src/python/bin_updater /opt/bin-updater/src/python/chezmoi_cli \
        > .venv/lib/python3.14/site-packages/bin-updater-image.pth \
    && rm -rf /root/.cache/uv
COPY --chmod=0555 src/renovate/bin-updater-sync /opt/bin-updater/bin-updater-sync
RUN chmod -R a-w /opt/bin-updater

USER 12021
WORKDIR /usr/src/app
