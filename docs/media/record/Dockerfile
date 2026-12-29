# The recipe for the image that records the README's GIFs. The GIFs in docs/media were recorded on a local image
# with the same tools and versions, not on an image built from this file. That image installed Claude Code with its
# install script. Here npm installs the same version, because the repo's shape scan refuses links to claude.ai.
# It also held the JuliaMono font from a local folder, which this recipe leaves out.
#
# Build it with `docker build -t IMAGE docs/media/record`, then pass IMAGE to the take command in record.sh.
FROM python:3.13.18-slim-trixie

ARG CLAUDE_VERSION=2.1.332
ARG VHS_VERSION=0.12.1
ARG TTYD_VERSION=1.7.7

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        bash ca-certificates chromium curl ffmpeg fonts-jetbrains-mono git nodejs npm procps tmux \
    && curl -fsSL -o /tmp/vhs.deb \
        "https://github.com/charmbracelet/vhs/releases/download/v${VHS_VERSION}/vhs_${VHS_VERSION}_$(dpkg --print-architecture).deb" \
    && apt-get install -y --no-install-recommends /tmp/vhs.deb \
    && rm -rf /tmp/vhs.deb /var/lib/apt/lists/*

RUN cd /tmp && binary="ttyd.$(uname -m)" base="https://github.com/tsl0922/ttyd/releases/download/${TTYD_VERSION}" \
    && curl -fsSL -O "$base/$binary" -O "$base/SHA256SUMS" \
    && grep " [*]\?$binary\$" SHA256SUMS | sha256sum -c - \
    && install -m 755 "$binary" /usr/local/bin/ttyd && rm -f "$binary" SHA256SUMS

RUN pip install --no-cache-dir pillow

RUN npm install -g "@anthropic-ai/claude-code@${CLAUDE_VERSION}" && npm cache clean --force

RUN useradd --uid 1000 --home-dir /home/sam --no-create-home sam \
    && mkdir -p /home/sam /opt/plugins \
    && chown sam:sam /home/sam /opt/plugins

RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-noto-color-emoji \
    && rm -rf /var/lib/apt/lists/* \
    && fc-cache -f

USER sam
WORKDIR /home/sam
ENV HOME=/home/sam IS_DEMO=1 CLAUDE_CODE_PLUGIN_CACHE_DIR=/opt/plugins ENABLE_CLAUDEAI_MCP_SERVERS=false \
    CLAUDE_CODE_DISABLE_OFFICIAL_MARKETPLACE_AUTOINSTALL=1 CLAUDE_CODE_DISABLE_FEEDBACK_SURVEY=1 \
    CLAUDE_CODE_DISABLE_TERMINAL_TITLE=1 DISABLE_AUTOUPDATER=1 COLORTERM=truecolor LANG=C.UTF-8 TZ=UTC \
    VHS_NO_SANDBOX=1
