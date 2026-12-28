FROM public.ecr.aws/docker/library/debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e AS builder

ARG TARGETARCH
COPY beads.toml /tmp/pin.toml

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl tar gzip \
    && rm -rf /var/lib/apt/lists/* \
    && arch="${TARGETARCH:-amd64}" \
    && BEADS_VERSION="$(awk -F'"' '/^version = / {print $2}' /tmp/pin.toml)" \
    && sha="$(awk -F'"' -v key="linux_$arch = " '$1 == key && length($2) == 64 {print $2}' /tmp/pin.toml)" \
    && test -n "$BEADS_VERSION" && test -n "$sha" \
    && archive="beads_${BEADS_VERSION}_linux_${arch}.tar.gz" \
    && curl -fsSL "https://github.com/gastownhall/beads/releases/download/v${BEADS_VERSION}/${archive}" -o "/tmp/${archive}" \
    && printf '%s  %s\n' "$sha" "/tmp/${archive}" | sha256sum -c - \
    && mkdir -p /home/agent/.local/bin \
    && tar -xzf "/tmp/${archive}" -C /home/agent/.local/bin bd \
    && chmod 0755 /home/agent/.local/bin/bd \
    && rm -f "/tmp/${archive}"

FROM scratch
COPY --from=builder --chown=1000:1000 /home/agent/.local/bin/bd /home/agent/.local/bin/bd
COPY gitconfig /etc/gitconfig
COPY --chown=1000:1000 bd-config.yaml /home/agent/.config/bd/config.yaml
