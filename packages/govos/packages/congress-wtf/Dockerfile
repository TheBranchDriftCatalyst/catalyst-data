# Build context is the REPO ROOT.
#   docker build -f packages/congress-wtf/Dockerfile .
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
    PYTHONUNBUFFERED=1 \
    DAGSTER_HOME=/dagster-home

WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY packages/congress-wtf/pyproject.toml packages/congress-wtf/
COPY packages/catalyst-spine/pyproject.toml packages/catalyst-spine/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package congress-wtf --no-install-workspace

COPY packages/congress-wtf/ packages/congress-wtf/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package congress-wtf

# NOTE: catalyst-spine's pyproject is copied for workspace resolution but the
# package is NOT installed here. ADR-0013 §5 — the dependency is single-directional
# and even this image must not be able to import the spine.

RUN mkdir -p /dagster-home /app/.local/stone && \
    useradd --create-home --uid 10002 wtf && \
    chown -R wtf:wtf /app /dagster-home
USER wtf

EXPOSE 3000
CMD ["dagster-webserver", "-h", "0.0.0.0", "-p", "3000", "-m", "congress_wtf.definitions"]
