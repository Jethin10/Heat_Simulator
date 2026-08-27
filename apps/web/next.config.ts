import type { NextConfig } from "next";
import path from "node:path";

const nextConfig: NextConfig = {
  output: "standalone",
  reactStrictMode: true,
  poweredByHeader: false,
  experimental: {
    webpackBuildWorker: false,
  },
  webpack(config) {
    config.resolve.alias["pixi.js"] = path.resolve(process.cwd(), "node_modules/pixi.js/dist/pixi.mjs");
    return config;
  },
};

export default nextConfig;
