FROM public.ecr.aws/docker/library/debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e AS builder

# renovate: datasource=npm depName=mise
ARG MISE_VERSION=2026.11.15
# renovate: datasource=github-releases depName=twpayne/chezmoi extractVersion=^v(?<version>.+)$
ARG CHEZMOI_VERSION=2.74.2
# renovate: datasource=github-releases depName=astral-sh/uv extractVersion=^(?<version>[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9})$
ARG UV_VERSION=0.13.13
# renovate: datasource=python-version depName=python extractVersion=^(?<version>3\.14\.[0-9]{1,9})$
ARG PYTHON_VERSION=3.14.10

ENV DEBIAN_FRONTEND=noninteractive \
    HOME=/home/agent \
    MISE_YES=1 \
    MISE_MINIMUM_RELEASE_AGE=7d \
    UV_EXCLUDE_NEWER=P7D \
    UV_PYTHON=/home/agent/.local/share/mise/installs/python/${PYTHON_VERSION}/bin/python3 \
    UV_PYTHON_PREFERENCE=system \
    PATH="/home/agent/.local/share/dotfiles/bootstrap/node_modules/.bin:/home/agent/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl xz-utils tar gzip nodejs npm \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /home/agent/.local/bin /home/agent/.config/mise /home/agent/.local/share/dotfiles/bootstrap \
    && npm install --prefix /home/agent/.local/share/dotfiles/bootstrap --no-audit --no-fund \
        --before="$(date -u -d '21 days ago' +%Y-%m-%dT%H:%M:%SZ)" mise@${MISE_VERSION} \
    && ln -sf /home/agent/.local/share/dotfiles/bootstrap/node_modules/.bin/mise /home/agent/.local/bin/mise \
    && printf '%s\n' \
        '[tools]' \
        "uv = \"${UV_VERSION}\"" \
        "chezmoi = \"${CHEZMOI_VERSION}\"" \
        "python = \"${PYTHON_VERSION}\"" \
        '' \
        '[settings]' \
        'minimum_release_age = "7d"' \
        'http_retries = 5' \
        '' \
        '[env]' \
        'UV_EXCLUDE_NEWER = "P7D"' \
        "UV_PYTHON = \"$UV_PYTHON\"" \
        'UV_PYTHON_PREFERENCE = "system"' \
        > /home/agent/.config/mise/config.toml \
    && cd /home/agent \
    && mise install \
    && for tool in uv chezmoi python3; do \
        ln -sf "$(mise which "$tool")" "/home/agent/.local/bin/$tool"; \
    done

FROM scratch
COPY --from=builder --chown=1000:1000 /home/agent/.local /home/agent/.local
COPY --from=builder --chown=1000:1000 /home/agent/.config/mise /home/agent/.config/mise
COPY install.sh /opt/dotfiles/install.sh
