import type { Metadata } from "next";
import localFont from "next/font/local";
import type { ReactNode } from "react";
import { MotionProvider } from "@/components/motion-provider";
import { ThemeProvider } from "@/components/theme-provider";
import { Toaster } from "@/components/ui/sonner";
import "./globals.css";

/* Source Serif 4 (OFL, src/fonts/OFL.txt), self-hosted so builds never fetch fonts (style guide §10). */
const sourceSerif = localFont({
  src: [
    { path: "../fonts/SourceSerif4Variable-Roman.woff2", style: "normal", weight: "200 900" },
    { path: "../fonts/SourceSerif4Variable-Italic.woff2", style: "italic", weight: "200 900" },
  ],
  variable: "--font-source-serif",
  display: "swap",
  // Apple devices set the serif in New York (ui-serif, first in --font-serif) and never need these.
  preload: false,
});

export const metadata: Metadata = {
  title: "Newsroom desk",
  description: "Read, check and approve the newsroom's stories.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={sourceSerif.variable} suppressHydrationWarning>
      <body className="font-sans antialiased">
        <ThemeProvider attribute="class" forcedTheme="light" enableSystem={false}>
          <MotionProvider>
            <div aria-hidden className="desk-backdrop" />
            {children}
            <Toaster />
          </MotionProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}
