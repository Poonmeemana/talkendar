import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Dev only: forward /api/* to the local FastAPI server (uvicorn on :8000).
  // Production routing to the Python function is configured on Vercel (Phase 0, Step 5).
  async rewrites() {
    // API_DEV_ORIGIN also lets a local production build (next start) reach a local API.
    if (process.env.NODE_ENV !== "development" && !process.env.API_DEV_ORIGIN) return [];
    return [{ source: "/api/:path*", destination: `${process.env.API_DEV_ORIGIN ?? "http://127.0.0.1:8000"}/api/:path*` }];
  },
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
