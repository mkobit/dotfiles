# renovate: datasource=docker depName=docker.io/sbx/antigravity-mixin
ARG AGY_VERSION=1.5.28
FROM docker.io/sbx/antigravity-mixin:${AGY_VERSION} AS agy

FROM scratch
COPY --from=agy --chown=1000:1000 /home/agent/.local/bin/agy /home/agent/.local/bin/agy
COPY --chown=1000:1000 antigravity-oauth-token settings.json /home/agent/.gemini/antigravity-cli/
COPY --chown=1000:1000 onboarding.json /home/agent/.gemini/antigravity-cli/cache/onboarding.json
