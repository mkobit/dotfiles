FROM public.ecr.aws/docker/library/debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e AS builder

ARG TARGETARCH
ARG BEADS_VERSION=1.4.2

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl tar gzip \
    && rm -rf /var/lib/apt/lists/* \
    && arch="${TARGETARCH:-amd64}" \
    && case "$arch" in \
        amd64) sha="14b7d8edd3c45a1799f45bdfdfcf1a57dd85a83ec05432d9bcc8f4eb434d676b" ;; \
        arm64) sha="984bb87255cba294343b22cc2e783531edf2e08842a1eb4b5568313dd80f3318" ;; \
        *) echo "Unsupported TARGETARCH: $arch" >&2; exit 1 ;; \
    esac \
    && archive="beads_${BEADS_VERSION}_linux_${arch}.tar.gz" \
    && curl -fsSL "https://github.com/gastownhall/beads/releases/download/v${BEADS_VERSION}/${archive}" -o "/tmp/${archive}" \
    && printf '%s  %s\n' "$sha" "/tmp/${archive}" | sha256sum -c - \
    && mkdir -p /home/agent/.local/bin \
    && tar -xzf "/tmp/${archive}" -C /home/agent/.local/bin bd \
    && chmod 0755 /home/agent/.local/bin/bd \
    && rm -f "/tmp/${archive}"

FROM scratch
COPY --from=builder --chown=1000:1000 /home/agent/.local/bin/bd /home/agent/.local/bin/bd
