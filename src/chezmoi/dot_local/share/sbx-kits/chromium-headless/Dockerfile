FROM public.ecr.aws/docker/library/debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e AS builder

# renovate: datasource=custom.chrome-stable depName=chrome-headless-shell
ARG CHROME_HEADLESS_SHELL_VERSION=158.0.8127.107

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl unzip \
    && rm -rf /var/lib/apt/lists/* \
    && curl -fsSL "https://storage.googleapis.com/chrome-for-testing-public/${CHROME_HEADLESS_SHELL_VERSION}/linux64/chrome-headless-shell-linux64.zip" -o /tmp/chrome-headless-shell-linux64.zip \
    && unzip -q /tmp/chrome-headless-shell-linux64.zip -d /opt \
    && chmod -R a+rX /opt/chrome-headless-shell-linux64 \
    && mkdir -p /home/agent/.local/bin \
    && ln -sf /opt/chrome-headless-shell-linux64/chrome-headless-shell /home/agent/.local/bin/chromium \
    && rm -f /tmp/chrome-headless-shell-linux64.zip

FROM scratch
COPY --from=builder /opt/chrome-headless-shell-linux64 /opt/chrome-headless-shell-linux64
COPY --from=builder --chown=1000:1000 /home/agent/.local/bin/chromium /home/agent/.local/bin/chromium
COPY 20-chromium-headless.sh /etc/profile.d/20-chromium-headless.sh
COPY install.sh /opt/sbx-kits/chromium-headless/install.sh
