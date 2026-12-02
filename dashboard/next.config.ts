import type { NextConfig } from "next";

// Static export: the FastAPI app serves dashboard/out. No Node server in production.
const nextConfig: NextConfig = {
  output: "export",
};

export default nextConfig;
