FROM public.ecr.aws/docker/library/debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e AS builder

# renovate: datasource=npm depName=@anthropic-ai/claude-code
ARG CLAUDE_VERSION=2.1.352

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates nodejs npm \
    && npm install --prefix /tmp/claude --no-audit --no-fund @anthropic-ai/claude-code@${CLAUDE_VERSION} \
    && install -D -m 0755 "$(readlink -f /tmp/claude/node_modules/.bin/claude)" /out/claude \
    && /out/claude --version

FROM scratch
COPY --from=builder --chown=1000:1000 /out/claude /home/agent/.local/bin/claude
COPY --chown=1000:1000 claude.json /home/agent/.claude.json
COPY managed-settings.json /etc/claude-code/managed-settings.json
