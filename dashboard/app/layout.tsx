import type { Metadata, Viewport } from "next";
import "@fontsource-variable/inter";
import "@fontsource/barlow-condensed/latin-700.css";
import "./globals.css";

export const metadata: Metadata = {
  title: "SELFMAX",
  robots: { index: false, follow: false },
  appleWebApp: { capable: true, title: "SELFMAX", statusBarStyle: "default" },
};

export const viewport: Viewport = {
  viewportFit: "cover", // the layout pads itself clear of the notch and home indicator
  themeColor: "#101114",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
