# Dev-mode image: runs the Vite dev server so Tilt's live_update gives hot reload.
# A production build is a separate target added when the UI exists.
#
# Build context is the REPO ROOT, matching the two Python images.
#   docker build -f packages/web/Dockerfile .
FROM node:24.24.0-bookworm-slim

# WORKDIR is /app/packages/web, not /app. ADR-0015 §1 puts module UI at
# packages/<pkg>/web, OUTSIDE this package, and the Vite alias resolves
# `@gov-os/spine-web` to ../catalyst-spine/web/src/index.ts. With WORKDIR=/app and
# `COPY packages/web/ ./` that path left the image entirely, so the container build
# failed on an import the local build resolved. Mirroring the repo layout inside the
# image keeps one relative path correct in both places.
WORKDIR /app/packages/web
ENV CI=1

COPY packages/web/package.json packages/web/yarn.lock ./
# --frozen-lockfile, not a `|| --no-lockfile` fallback. The fallback silently
# resolved fresh versions whenever the lockfile was absent or stale, which is
# exactly the drift a lockfile exists to prevent — and it turned a missing
# yarn.lock into a slow build rather than a loud error.
RUN yarn install --frozen-lockfile --non-interactive

COPY packages/web/ ./
# The module trees. Listed explicitly rather than `COPY packages/ ./packages/` so a
# plain `docker build .` outside Tilt does not pull the Python sources into a Node
# image. Add a line here when a second package gains a web/ directory — ADR-0015 §3
# deliberately does not pre-create one for congress-wtf.
COPY packages/catalyst-spine/web/ /app/packages/catalyst-spine/web/

# /app MUST be owned by the runtime user. k8s/base/web/deployment.yaml sets
# runAsUser: 1000 (the image's `node` user) under the namespace's `restricted`
# pod-security profile, and a root-owned /app made the container fail to start:
#
#   failed to load config from /app/vite.config.ts
#   Error: EACCES: permission denied, open '/app/vite.config.ts.timestamp-….mjs'
#
# Vite bundles vite.config.ts to a SIBLING temp file before loading it, so the
# working directory itself has to be writable — not just node_modules. Tilt's
# live_update also syncs into /app/src as this same user, so the chown is what
# makes hot reload possible at all.
RUN chown -R node:node /app
USER node

EXPOSE 5173
CMD ["yarn", "dev"]
