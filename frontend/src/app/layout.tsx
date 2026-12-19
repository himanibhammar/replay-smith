import type { Metadata } from "next";
import { ReactNode } from "react";
import { AppShell } from "@/components/layout/AppShell";
import "./globals.css";

export const metadata: Metadata = { title: "ReplaySmith", description: "Turn production failures into reproducible regression tests." };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body><a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-surface focus:p-3">Skip to content</a><AppShell><div id="main">{children}</div></AppShell></body>
    </html>
  );
}
