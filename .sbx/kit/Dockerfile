FROM public.ecr.aws/docker/library/debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e AS builder

ENV DEBIAN_FRONTEND=noninteractive \
    HOME=/home/agent \
    MISE_YES=1 \
    MISE_MINIMUM_RELEASE_AGE=7d \
    UV_EXCLUDE_NEWER=P7D \
    UV_PYTHON=/home/agent/.local/share/mise/installs/python/3.14.10/bin/python3 \
    UV_PYTHON_PREFERENCE=system \
    PATH="/home/agent/.local/share/dotfiles/bootstrap/node_modules/.bin:/home/agent/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl xz-utils tar gzip nodejs npm \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /home/agent/.local/bin /home/agent/.config/mise /home/agent/.local/share/dotfiles/bootstrap \
    && npm install --prefix /home/agent/.local/share/dotfiles/bootstrap --no-audit --no-fund \
        --before="$(date -u -d '21 days ago' +%Y-%m-%dT%H:%M:%SZ)" mise@2026.11.15 \
    && ln -sf /home/agent/.local/share/dotfiles/bootstrap/node_modules/.bin/mise /home/agent/.local/bin/mise \
    && printf '%s\n' \
        '[tools]' \
        'uv = "0.12.10"' \
        'chezmoi = "2.74.0"' \
        'python = "3.14.10"' \
        '' \
        '[settings]' \
        'minimum_release_age = "7d"' \
        'http_retries = 5' \
        '' \
        '[env]' \
        'UV_EXCLUDE_NEWER = "P7D"' \
        'UV_PYTHON = "/home/agent/.local/share/mise/installs/python/3.14.10/bin/python3"' \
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
