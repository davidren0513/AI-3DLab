# Stage 1: Build PrintLab Studio React frontend
FROM node:22-slim AS frontend-builder
WORKDIR /src/Harness/studio
COPY Harness/studio/package.json Harness/studio/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY Harness/studio/ ./
RUN npm run build

# Stage 2: PrintLab Studio Python runtime
FROM python:3.12-slim AS runtime

ARG INSTALL_BLENDER=0
ARG INSTALL_CAD=0
ARG INSTALL_SLICER=0
ARG BAMBU_STUDIO_URL="https://github.com/bambulab/BambuStudio/releases/download/v02.09.02.65/BambuStudio_ubuntu24.04-v02.09.02.65-20261208142859.AppImage"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PRINTLAB_ROOT=/app \
    PYTHONPATH=/app/Harness \
    PRINTLAB_STUDIO_HOST=0.0.0.0 \
    PRINTLAB_STUDIO_PORT=8018 \
    PRINTLAB_ALLOW_PRIVATE_LAN=1

WORKDIR /app

# Optional headless Blender + system libs for CAD/trimesh rendering
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends ca-certificates; \
    if [ "$INSTALL_BLENDER" = "1" ]; then \
        apt-get install -y --no-install-recommends \
            blender xvfb libgl1 libgl1-mesa-dri libegl1 libglu1-mesa \
            libxi6 libxrender1 libxkbcommon0 libglib2.0-0 libsm6 libx11-6 libfontconfig1; \
        printf '%s\n' \
            '#!/bin/sh' \
            'if [ "${1:-}" = "--version" ]; then exec /usr/bin/blender "$@"; fi' \
            'export LIBGL_ALWAYS_SOFTWARE=1' \
            'export GALLIUM_DRIVER=llvmpipe' \
            'if [ -z "${DISPLAY:-}" ] && command -v xvfb-run >/dev/null 2>&1; then' \
            '  exec xvfb-run -a -s "-screen 0 1280x960x24" /usr/bin/blender "$@"' \
            'fi' \
            'exec /usr/bin/blender "$@"' \
            > /usr/local/bin/printlab-blender; \
        chmod +x /usr/local/bin/printlab-blender; \
    fi; \
    if [ "$INSTALL_CAD" = "1" ]; then \
        apt-get install -y --no-install-recommends \
            libgl1 libglu1-mesa libxrender1 libxext6 libglib2.0-0 libsm6 libx11-6 libfontconfig1; \
    fi; \
    rm -rf /var/lib/apt/lists/*

# Install Python dependencies first so code edits in Harness/printlab reuse Docker cache
RUN set -eux; \
    pip install --no-cache-dir \
        "fastapi>=0.115,<1" "uvicorn>=0.30,<1" "httpx>=0.27,<1" "Pillow>=11,<14" "portalocker>=3,<5"; \
    if [ "$INSTALL_CAD" = "1" ]; then \
        pip install --no-cache-dir "trimesh>=4,<5" "cadquery>=2.5,<3"; \
    fi

RUN set -eux; \
    if [ "$INSTALL_BLENDER" = "1" ]; then \
        apt-get update; \
        apt-get install -y --no-install-recommends xauth python3-numpy; \
        rm -rf /var/lib/apt/lists/*; \
    fi

# Optional headless Bambu Studio CLI slicer (official profiles bundled under /opt/bambu-studio/resources/profiles)
RUN set -eux; \
    if [ "$INSTALL_SLICER" = "1" ]; then \
        DEBIAN_FRONTEND=noninteractive apt-get update; \
        DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
            curl xvfb xauth libgtk-3-0t64 libwebkit2gtk-4.1-0 libgl1 libgl1-mesa-dri libegl1 libglu1-mesa; \
        rm -rf /var/lib/apt/lists/*; \
        mkdir -p /tmp/bs-install /opt/bambu-studio; \
        curl -fSL "$BAMBU_STUDIO_URL" -o /tmp/bs-install/BambuStudio.AppImage; \
        chmod +x /tmp/bs-install/BambuStudio.AppImage; \
        cd /tmp/bs-install && ./BambuStudio.AppImage --appimage-extract >/dev/null; \
        mv /tmp/bs-install/squashfs-root/* /opt/bambu-studio/; \
        chmod -R a+rX /opt/bambu-studio; \
        rm -rf /tmp/bs-install; \
        printf '%s\n' \
            '#!/bin/sh' \
            'export LC_ALL=C' \
            'export LIBGL_ALWAYS_SOFTWARE=1' \
            'export GALLIUM_DRIVER=llvmpipe' \
            'export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/tmp/printlab-xdg}"' \
            'mkdir -p "$XDG_RUNTIME_DIR"' \
            'if [ -z "${DISPLAY:-}" ] && command -v xvfb-run >/dev/null 2>&1; then' \
            '  exec xvfb-run -a -s "-screen 0 1280x960x24" /opt/bambu-studio/AppRun "$@"' \
            'fi' \
            'exec /opt/bambu-studio/AppRun "$@"' \
            > /usr/local/bin/printlab-slicer; \
        chmod +x /usr/local/bin/printlab-slicer; \
    fi

# Copy application code, templates, docs, and built frontend
COPY AGENTS.md LICENSE.md NOTICE.txt /app/
COPY Harness /app/Harness
RUN pip install --no-cache-dir --no-deps /app/Harness
COPY --from=frontend-builder /src/Harness/studio/dist /app/Harness/studio/dist
COPY Skills /app/Skills
COPY Templates /app/Templates
COPY config /app/config
COPY docs /app/docs
COPY scripts /app/scripts

# Keep clean shipped Context/Library seed copies so mounted volumes stay populated
COPY Context /opt/printlab-seed/Context
COPY Library /opt/printlab-seed/Library

RUN chmod +x /app/scripts/docker-entrypoint.sh \
    && mkdir -p /app/Project /app/Runtime/private /app/Context /app/Library

EXPOSE 8018

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8018/api/health', timeout=3)" || exit 1

ENTRYPOINT ["/app/scripts/docker-entrypoint.sh"]
