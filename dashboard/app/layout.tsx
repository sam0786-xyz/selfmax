import type { Metadata, Viewport } from "next";
import { Instrument_Sans, Instrument_Serif } from "next/font/google";
import "./globals.css";

// Downloaded at build time and served by the app: no requests to Google when the page loads.
// Instrument Sans for the interface; Instrument Serif only for page titles, like the heading of a journal page.
const sans = Instrument_Sans({ subsets: ["latin"], weight: ["400", "500", "600"], variable: "--font-sans" });
const serif = Instrument_Serif({ subsets: ["latin"], weight: "400", variable: "--font-serif" });

export const metadata: Metadata = {
  title: "SELFMAX",
  robots: { index: false, follow: false },
  appleWebApp: { capable: true, title: "SELFMAX", statusBarStyle: "default" },
};

export const viewport: Viewport = {
  viewportFit: "cover", // the layout pads itself clear of the notch and home indicator
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f7f6f3" },
    { media: "(prefers-color-scheme: dark)", color: "#121110" },
  ],
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${sans.variable} ${serif.variable}`}>
      <body>{children}</body>
    </html>
  );
}
