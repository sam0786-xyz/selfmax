import type { Metadata, Viewport } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "SELFMAX",
  robots: { index: false, follow: false },
  appleWebApp: { capable: true, title: "SELFMAX", statusBarStyle: "default" },
};

export const viewport: Viewport = {
  viewportFit: "cover", // the layout pads itself clear of the notch and home indicator
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f6f6f4" },
    { media: "(prefers-color-scheme: dark)", color: "#161615" },
  ],
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
