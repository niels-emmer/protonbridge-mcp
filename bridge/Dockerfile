FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
    && apt-get install -y --no-install-recommends software-properties-common \
    && add-apt-repository universe \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        # Bridge runtime deps
        libsecret-1-0 \
        libgl1 \
        libegl1 \
        libopengl0 \
        libglib2.0-0 \
        libdbus-1-3 \
        libxcb-cursor0 \
        libpulse-mainloop-glib0 \
        libfido2-1 \
        fonts-dejavu \
        # Keychain: pass + gnupg (Bridge requires a supported credential store)
        pass \
        gnupg \
        # Port forwarding bridge's localhost ports to Docker network
        socat \
        netcat-openbsd \
        wget \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

ARG BRIDGE_VERSION=3.27.2
# SHA256 of protonmail-bridge_3.27.2-1_amd64.deb (verified against Proton's
# published .sig with bridge_pubkey.gpg, fingerprint
# D51E 64D3 E63E DC3E EF78 64CE E2C7 5D68 E623 4B07).
ARG BRIDGE_SHA256=cf08332dcc4a332c3592476855e2007e6daadbcdac11fab6af83470a3255a8dc
# Proton Bridge ships an amd64 .deb only — fail fast on other architectures.
RUN [ "$(dpkg --print-architecture)" = "amd64" ] \
    || (echo "ERROR: Proton Bridge ships an amd64 .deb only; this host is $(dpkg --print-architecture)" && exit 1)
# Use "apt install ./file.deb" so apt resolves and installs deps automatically
RUN wget -q \
    "https://github.com/ProtonMail/proton-bridge/releases/download/v${BRIDGE_VERSION}/protonmail-bridge_${BRIDGE_VERSION}-1_amd64.deb" \
    -O /tmp/bridge.deb \
    && echo "${BRIDGE_SHA256}  /tmp/bridge.deb" | sha256sum -c - \
    && apt-get install -y /tmp/bridge.deb \
    && rm /tmp/bridge.deb

COPY entrypoint.sh /entrypoint.sh
COPY first-run.sh  /first-run.sh
RUN chmod +x /entrypoint.sh /first-run.sh

# 12143 / 12025 are the socat-forwarded versions of Bridge's 1143/1025
EXPOSE 12143 12025

ENTRYPOINT ["/entrypoint.sh"]
