import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Bio-Alpha Terminal — Headless Biotech Patents, FDA & SEC 8-K Intelligence",
  description:
    "Institutional Biotech & Pharma Data Arbitrage Terminal. Live US Federal registry ingestion (ClinicalTrials.gov, OpenFDA, SEC EDGAR 8-K, USPTO/Hatch-Waxman Patents) with zero-hallucination citation verification.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="dark">
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
        <link
          href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600;700&display=swap"
          rel="stylesheet"
        />
      </head>
      <body className="min-h-screen bg-[#070b14] text-slate-100 antialiased selection:bg-emerald-500/30 selection:text-emerald-200">
        {children}
      </body>
    </html>
  );
}
