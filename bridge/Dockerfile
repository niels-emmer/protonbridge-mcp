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
# Use "apt install ./file.deb" so apt resolves and installs deps automatically
RUN wget -q \
    "https://github.com/ProtonMail/proton-bridge/releases/download/v${BRIDGE_VERSION}/protonmail-bridge_${BRIDGE_VERSION}-1_amd64.deb" \
    -O /tmp/bridge.deb \
    && apt-get install -y /tmp/bridge.deb \
    && rm /tmp/bridge.deb

COPY entrypoint.sh /entrypoint.sh
COPY first-run.sh  /first-run.sh
RUN chmod +x /entrypoint.sh /first-run.sh

# 12143 / 12025 are the socat-forwarded versions of Bridge's 1143/1025
EXPOSE 12143 12025

ENTRYPOINT ["/entrypoint.sh"]
