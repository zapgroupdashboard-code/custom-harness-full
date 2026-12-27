# Custom image for the agent-harness sandbox.
# Built from the official python:3.11-slim-bookworm image — Debian 12
# with Python 3.11 and pip. Everything else (Node, CLI toolbelt) is
# added below.

FROM python:3.11-slim-bookworm

# Set noninteractive mode so apt doesn't try to prompt.
ENV DEBIAN_FRONTEND=noninteractive

# --- System CLIs ---
# Install common utilities the agent may use via bash. We do this in a
# single RUN command to keep the image layer count small and to allow apt's
# cache to be cleaned up in the same layer.
RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    curl \
    wget \
    jq \
    unzip \
    zip \
    less \
    tree \
    ripgrep \
    fd-find \
    sqlite3 \
    openssl \
    build-essential \
 && rm -rf /var/lib/apt/lists/*

# Debian names the fd binary `fdfind` to avoid conflict with an older tool.
# Symlink `fd` -> `fdfind` so the agent (and any script it writes) can use
# the standard name.
RUN ln -s /usr/bin/fdfind /usr/local/bin/fd

# --- Node.js 20 LTS ---
# Install via NodeSource. This is the standard production-grade way to get
# a current Node on a Debian/Ubuntu system — Debian's own nodejs package
# is often several major versions behind.
RUN curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
 && apt-get install -y --no-install-recommends nodejs \
 && rm -rf /var/lib/apt/lists/*

# --- Python packages ---
# ChromaDB, so code the agent runs in the sandbox can open the vector store.
# --no-cache-dir keeps pip's download cache out of the image layer.
RUN pip install --no-cache-dir "chromadb>=1.0"
# Tavily client, for web search from inside the sandbox.
RUN pip install --no-cache-dir tavily-python

# --- Browser ---
# Playwright with Chromium, both the headless build and the full one. Used by the
# browser_* tools, and free for the agent's own Python scripts. The shared path
# lets every user find it. TigerVNC is the screen that shows the full browser.
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN pip install --no-cache-dir "playwright==1.66.1" \
 && playwright install --with-deps chromium \
 && apt-get install -y --no-install-recommends tigervnc-standalone-server tigervnc-tools \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home browser
# uvx, which starts many MCP servers written in Python.
RUN pip install --no-cache-dir uv

COPY browser.py /opt/harness/browser.py

# --- Working directory ---
# When a bash command runs inside the container, it starts here. This is
# also where the host's workspace bind-mounts (see harness/config.py's
# SANDBOX_WORKSPACE_PATH).
WORKDIR /workspace

# Sanity: the base image already includes `sleep`, and the Sandbox class
# runs `sleep infinity` as the container's main process, so we don't need
# to set a CMD or ENTRYPOINT here. The container runs as long as we tell
# it to, executes commands via exec_run.