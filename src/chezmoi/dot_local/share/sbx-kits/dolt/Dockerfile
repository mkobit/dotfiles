FROM public.ecr.aws/docker/library/debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e AS builder

ARG TARGETARCH
ARG DOLT_VERSION=2.8.3

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl tar gzip \
    && rm -rf /var/lib/apt/lists/* \
    && arch="${TARGETARCH:-amd64}" \
    && case "$arch" in \
        amd64) sha="48841c8c8f84de37703ebf42225a7d2d0bd44a5b837339e63d9d11eb794c4d65" ;; \
        arm64) sha="4f2ac2eaea8337b49c93a973f520aea7fd2702a92e2a55903ef0cea33cdcf1b1" ;; \
        *) echo "Unsupported TARGETARCH: $arch" >&2; exit 1 ;; \
    esac \
    && archive="dolt-linux-${arch}.tar.gz" \
    && curl -fsSL "https://github.com/dolthub/dolt/releases/download/v${DOLT_VERSION}/${archive}" -o "/tmp/${archive}" \
    && printf '%s  %s\n' "$sha" "/tmp/${archive}" | sha256sum -c - \
    && mkdir -p /home/agent/.local/bin \
    && tar -xzf "/tmp/${archive}" --strip-components=2 -C /home/agent/.local/bin "dolt-linux-${arch}/bin/dolt" \
    && chmod 0755 /home/agent/.local/bin/dolt \
    && rm -f "/tmp/${archive}"

FROM scratch
COPY --from=builder --chown=1000:1000 /home/agent/.local/bin/dolt /home/agent/.local/bin/dolt
