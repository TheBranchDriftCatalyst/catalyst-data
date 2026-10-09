import { fileURLToPath, URL } from "node:url";

import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  // ADR-0015 §4: module UI is SOURCE resolved by alias, not a package. No yarn workspace is
  // introduced — yarn classic cannot declare members outside the workspace root, so a
  // per-module package.json would force a root package.json, which is the file that decides
  // whether the repo installs under yarn 1 or yarn 4. These two aliases must stay in step
  // with `paths` in tsconfig.json; `yarn lint` and the Vite build would disagree otherwise.
  resolve: {
    // Same hazard as tsconfig's `paths["*"]`: a module outside packages/web would
    // otherwise resolve React and react-router from catalyst-devspace/node_modules, giving
    // the bundle two copies of React and a runtime hook error.
    dedupe: ["react", "react-dom", "react-router", "openapi-fetch"],
    // `dedupe` is doing double duty here and it is worth saying why. tsconfig `paths`
    // teaches tsc where the shell's node_modules is, but ROLLUP uses Node resolution
    // from the importing file — and a module under packages/<pkg>/web has no
    // node_modules up its tree. So every bare runtime specifier a module imports must
    // appear here or `yarn build` fails while `yarn lint` passes, which is the worst
    // split because the type-check gate goes green. Verified: omitting openapi-fetch
    // produced "Rollup failed to resolve import" from the module's api/client.ts.
    // THE ALIAS BELOW DEPENDS ON THE IMAGE LAYOUT, and that coupling has broken the dev
    // loop twice. `../catalyst-spine/web/src/index.ts` is resolved RELATIVE TO THIS FILE,
    // so it only works when the container mirrors the repo layout — WORKDIR
    // /app/packages/web with the module tree at /app/packages/catalyst-spine/web. An image
    // built with WORKDIR=/app and `COPY packages/web/ ./` puts this file at /app and sends
    // the alias to /catalyst-spine/..., outside the image entirely.
    //
    // What made it expensive both times is that NOTHING REPORTS IT. Tilt's live_update
    // syncs into /app/packages/web/src, which a stale container simply does not serve; the
    // sync succeeds, Tilt shows the resource green with a 2-second "build", and Vite
    // answers every request with a 500. Observed: updateStatus ok, runtimeStatus ok,
    // buildHistory 2.1s, while `curl /src/modules.ts` returned "Failed to resolve import".
    //
    // If this import fails again, check the container layout FIRST (`kubectl exec
    // deploy/web -- ls /app`) rather than the alias — the alias has been right both times.
    alias: {
      "@gov-os/web-contract": fileURLToPath(new URL("./contract/index.ts", import.meta.url)),
      "@gov-os/spine-web": fileURLToPath(
        new URL("../catalyst-spine/web/src/index.ts", import.meta.url),
      ),
    },
  },
  server: {
    // 0.0.0.0 inside the container; Tilt port-forwards to 127.0.0.1 on the host,
    // which is what satisfies SPEC §15's loopback requirement in the dev loop.
    host: "0.0.0.0",
    port: 5173,
    strictPort: true,
    // Vite >=5 rejects requests whose Host header is not allow-listed (the DNS-
    // rebinding guard). IP-literal Hosts are exempt, so the kubelet readiness probe
    // (Host: 10.42.x.y:5173) passes without help, and Tilt's port-forward arrives as
    // Host: localhost:5173, which is allow-listed by default. Both in-cluster service
    // names are listed explicitly so reaching the UI as `web:5173` from another pod —
    // or through an overlay's ingress — does not 403 with a message about
    // `server.allowedHosts` that reads like a Vite bug.
    allowedHosts: ["localhost", "web", "web.gov-os.svc.cluster.local"],
    // The SPA talks to the spine API through this proxy so there is no CORS
    // configuration to get wrong in dev, and no API base URL baked into assets.
    // `ws: true` ON `/v1` IS LOAD-BEARING, and its absence fails in the most expensive
    // possible way. `/v1/changes/stream` is a websocket; without `ws` Vite proxies the
    // upgrade request as ordinary HTTP, the handshake never completes, and the browser
    // reports a socket that closed immediately — which looks exactly like a backend that
    // refused the connection. The module then renders its "stream failed" state, which is
    // the honest state for what it observed and the wrong place to go looking.
    //
    // `/health` has no socket and is left alone: enabling the upgrade on a route that
    // serves none would only widen what the dev proxy will forward.
    proxy: {
      "/v1": {
        target: process.env.SPINE_API_URL ?? "http://spine-api:8000",
        changeOrigin: true,
        ws: true,
      },
      "/health": { target: process.env.SPINE_API_URL ?? "http://spine-api:8000", changeOrigin: true },
    },
    watch: { usePolling: true },
  },
});
