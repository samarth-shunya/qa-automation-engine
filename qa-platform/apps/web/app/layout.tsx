import type { Metadata } from "next";
import { Space_Grotesk, Inter, JetBrains_Mono } from "next/font/google";
import Link from "next/link";
import { ShunyaLogo } from "@/components/ShunyaLogo";
import "./globals.css";

const display = Space_Grotesk({
  subsets: ["latin"],
  weight: ["500", "600", "700"],
  variable: "--font-display",
  display: "swap",
});
const sans = Inter({
  subsets: ["latin"],
  variable: "--font-sans",
  display: "swap",
});
const mono = JetBrains_Mono({
  subsets: ["latin"],
  weight: ["400", "500", "600"],
  variable: "--font-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Shunya QA Engine",
  description:
    "Upload an app and your test cases — Shunya's QA engine runs them on real devices and reports what broke.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html
      lang="en"
      className={`h-full ${display.variable} ${sans.variable} ${mono.variable}`}
    >
      <body className="min-h-full flex flex-col bg-paper text-text-2">
        <header className="sticky top-0 z-40 border-b border-line bg-surface/85 backdrop-blur-md">
          <div className="mx-auto flex max-w-6xl items-center gap-3 px-6 py-3">
            <Link href="/" className="rounded-lg" aria-label="Shunya QA Engine — home">
              <ShunyaLogo />
            </Link>
            <span className="ml-auto flex items-center gap-2 text-xs font-medium text-muted">
              <span className="hidden sm:inline">Android QA automation</span>
              <span className="rounded-full border border-line bg-surface-2 px-2 py-0.5 font-data text-[11px] text-text-2">
                v0.2
              </span>
            </span>
          </div>
          {/* signature: the logo's blue→green split, as a hairline rail */}
          <div className="brand-rail h-[2px] w-full opacity-90" />
        </header>
        <main className="flex-1">{children}</main>
        <footer className="border-t border-line">
          <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-4 gap-y-1 px-6 py-4 text-xs text-muted">
            <span className="font-medium text-text-2">Shunya QA Engine</span>
            <span className="text-line-strong">·</span>
            <span>Runs your test cases on real devices — no calibration.</span>
            <a
              href="/writing-test-cases.html"
              className="ml-auto font-medium text-brand-600 hover:text-brand-700"
            >
              Writing test cases →
            </a>
          </div>
        </footer>
      </body>
    </html>
  );
}
