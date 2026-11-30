import type { NextConfig } from "next";

// The Python API runs as its own Vercel project. The site sends /api/* there through a
// rewrite, so the browser sees one origin (the owner's session cookie just works).
const API_ORIGIN = process.env.API_ORIGIN ?? (process.env.VERCEL ? "https://guard-desk-api.vercel.app" : "http://127.0.0.1:8020");

// What every page is sent with: it may not be framed by other sites (except the
// portfolio), given another base address, or embed plug-ins.
const PORTFOLIO = "https://uzair-khan-lac.vercel.app";
const securityHeaders = [
  { key: "Content-Security-Policy", value: `frame-ancestors 'self' ${PORTFOLIO}; base-uri 'self'; object-src 'none'; form-action 'self'` },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=(), usb=()" },
];

const nextConfig: NextConfig = {
  // Development only: lets the dev server be opened as 127.0.0.1 as well as localhost.
  allowedDevOrigins: ["127.0.0.1"],
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_ORIGIN}/api/:path*` }];
  },
};

export default nextConfig;
