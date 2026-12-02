import type { MetadataRoute } from "next";

export const dynamic = "force-static";

// Lets "Add to Home Screen" open SELFMAX full-screen, like an app.
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "SELFMAX",
    short_name: "SELFMAX",
    start_url: "/",
    display: "standalone",
    background_color: "#101411",
    theme_color: "#005f3a",
    icons: [{ src: "/icon.png", sizes: "512x512", type: "image/png" }],
  };
}
