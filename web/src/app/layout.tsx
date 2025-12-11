import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Recall Lookup",
  description: "UPC recall lookup with evidence and lot/best-by filters",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-slate-50 text-slate-900">
        <div className="mx-auto max-w-5xl px-4 py-10">{children}</div>
      </body>
    </html>
  );
}
