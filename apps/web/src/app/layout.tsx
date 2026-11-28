import type { Metadata } from "next";
import type { ReactNode } from "react";
import { MotionProvider } from "@/components/motion-provider";
import { ThemeProvider } from "@/components/theme-provider";
import "./globals.css";

export const metadata: Metadata = {
  title: "Newsroom desk",
  description: "Read, check and approve the newsroom's stories.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="font-sans antialiased">
        <ThemeProvider attribute="class" forcedTheme="light" enableSystem={false}>
          <MotionProvider>
            <div aria-hidden className="desk-backdrop" />
            {children}
          </MotionProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}
