FROM public.ecr.aws/docker/library/debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e AS builder

# renovate: datasource=npm depName=mise
ARG MISE_VERSION=2026.11.15
# renovate: datasource=github-releases depName=twpayne/chezmoi extractVersion=^v(?<version>.+)$
ARG CHEZMOI_VERSION=2.74.2

ENV DEBIAN_FRONTEND=noninteractive \
    HOME=/home/agent \
    MISE_YES=1 \
    MISE_MINIMUM_RELEASE_AGE=7d \
    PATH="/home/agent/.local/share/personal-base/bootstrap/node_modules/.bin:/home/agent/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl xz-utils tar gzip nodejs npm \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /home/agent/.local/bin /home/agent/.local/share/personal-base/bootstrap \
    && npm install --prefix /home/agent/.local/share/personal-base/bootstrap --no-audit --no-fund \
        --before="$(date -u -d '21 days ago' +%Y-%m-%dT%H:%M:%SZ)" mise@${MISE_VERSION} \
    && ln -sf /home/agent/.local/share/personal-base/bootstrap/node_modules/.bin/mise /home/agent/.local/bin/mise \
    && mise install chezmoi@${CHEZMOI_VERSION} \
    && ln -sf "$(mise which --tool chezmoi@${CHEZMOI_VERSION} chezmoi)" /home/agent/.local/bin/chezmoi

FROM scratch
COPY --from=builder --chown=1000:1000 /home/agent/.local /home/agent/.local
COPY 10-personal-base.sh /etc/profile.d/10-personal-base.sh
COPY install.sh /opt/sbx-kits/personal-base/install.sh
