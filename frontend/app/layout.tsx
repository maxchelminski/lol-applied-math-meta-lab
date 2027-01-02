import type { Metadata } from "next";
import { Inter, JetBrains_Mono } from "next/font/google";
import "./globals.css";
import { CommandPalette } from "@/components/CommandPalette";
import { TopProgressBar } from "@/components/TopProgressBar";
import { FilterProvider } from "@/lib/filters";

const inter = Inter({
  subsets: ["latin"],
  variable: "--font-sans",
  display: "swap",
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "League Meta Lab",
  description:
    "Minimal League of Legends analytics powered by WPA, causal scaling, and spectral graph theory.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html
      lang="en"
      className={`dark ${inter.variable} ${jetbrainsMono.variable}`}
    >
      <body className="min-h-screen bg-[#07090e] font-sans text-zinc-100 antialiased selection:bg-emerald-500/25 selection:text-emerald-200">
        <FilterProvider>
          <TopProgressBar />
          <CommandPalette />
          {children}
        </FilterProvider>
      </body>
    </html>
  );
}
