import type { Metadata, Viewport } from "next";
import { Hanken_Grotesk, Outfit, Red_Hat_Mono } from "next/font/google";
import "./globals.css";

// Downloaded at build time and served by the app: no requests to Google when the page loads.
const outfit = Outfit({ subsets: ["latin"], weight: ["500", "600", "700"], variable: "--font-outfit" });
const hanken = Hanken_Grotesk({ subsets: ["latin"], weight: ["400", "500", "600", "700"], variable: "--font-hanken" });
const mono = Red_Hat_Mono({ subsets: ["latin"], weight: ["400", "500", "600"], variable: "--font-red-hat-mono" });

export const metadata: Metadata = {
  title: "SELFMAX",
  robots: { index: false, follow: false },
  appleWebApp: { capable: true, title: "SELFMAX", statusBarStyle: "default" },
};

export const viewport: Viewport = {
  viewportFit: "cover", // the layout pads itself clear of the notch and home indicator
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f6fbf4" },
    { media: "(prefers-color-scheme: dark)", color: "#101411" },
  ],
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${outfit.variable} ${hanken.variable} ${mono.variable}`}>
      <body>{children}</body>
    </html>
  );
}
