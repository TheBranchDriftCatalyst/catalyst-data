import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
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
    proxy: {
      "/v1": { target: process.env.SPINE_API_URL ?? "http://spine-api:8000", changeOrigin: true },
      "/health": { target: process.env.SPINE_API_URL ?? "http://spine-api:8000", changeOrigin: true },
    },
    watch: { usePolling: true },
  },
});
