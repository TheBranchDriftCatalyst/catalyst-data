# Build context is the REPO ROOT (uv workspace needs the root pyproject + lock).
#   docker build -f packages/catalyst-spine/Dockerfile .
# IMAGE TAG CORRECTED at scaffold completion. The written tag was
# `ghcr.io/astral-sh/uv:0.12-python3.13-bookworm-slim`, which does not exist and
# failed the build with "not found". astral publishes TWO independent tag series on
# this repo and they are not the same numbering:
#   ghcr.io/astral-sh/uv:0.12.22                      the standalone-binary image
#   ghcr.io/astral-sh/uv:<v>-python3.13-bookworm-slim the python-base images
# The python-base series tops out at 0.9.30 (0.9.31, 0.10.x, 0.11.x and 0.12.x all
# 404), and the floating `python3.13-bookworm-slim` tag resolves to that same 0.9.30
# image. So 0.9.30 is the newest pinnable python3.13 base, not a downgrade choice.
#
# The devshell's uv is 0.12.22 and writes `uv.lock` at revision 5. Verified by
# running it: uv 0.9.30 reads that lockfile and resolves identical versions, so the
# build/host skew is real but harmless. Digest-pinned per SPEC §2.2.
FROM ghcr.io/astral-sh/uv:0.9.30-python3.13-bookworm-slim@sha256:531f855bda2c73cd6ef67d56b733b357cea384185b3022bd09f05e002cd144ca

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependency layer: resolved from the lockfile without the source, so editing code
# does not invalidate it. --no-install-workspace installs third-party deps only.
COPY pyproject.toml uv.lock ./
COPY packages/catalyst-spine/pyproject.toml packages/catalyst-spine/
COPY packages/congress-wtf/pyproject.toml packages/congress-wtf/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package catalyst-spine --no-install-workspace

COPY packages/catalyst-spine/ packages/catalyst-spine/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package catalyst-spine

# Non-root. Nothing here needs privileges, and k8s/base/namespace.yaml enforces
# the restricted pod-security profile.
RUN useradd --create-home --uid 10001 spine && chown -R spine:spine /app
USER spine

EXPOSE 8000
# 0.0.0.0 inside the container only. Loopback binding in dev is provided by Tilt's
# port_forward, which binds 127.0.0.1 on the host (SPEC §15).
CMD ["uvicorn", "catalyst_spine.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
