import type { NextConfig } from "next";

// Production is a static export served by App Platform, with the API on the same origin at /api
// (ADR-0052). In development, Next proxies /api to the local core API instead.
const dev = process.env.NODE_ENV === "development";
const devApi = process.env.ATHENA_DEV_API ?? "http://127.0.0.1:8080";

const config: NextConfig = {
  ...(dev
    ? { rewrites: async () => [{ source: "/api/:path*", destination: `${devApi}/api/:path*` }] }
    : { output: "export" as const }),
  trailingSlash: true,
  images: { unoptimized: true },
  transpilePackages: ["@athena/api-client", "@athena/schemas-ts"],
};

export default config;
