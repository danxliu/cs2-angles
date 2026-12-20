import type { Metadata } from "next";
import { Inter } from "next/font/google";
import "./globals.css";

const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
  display: "swap",
});

export const metadata: Metadata = {
  title: "CS2 Angles",
  description: "CS2 pro match angle-holding analytics",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={`${inter.variable} dark h-full antialiased`}>
      <body className="h-full overflow-hidden bg-[#09090b] font-sans text-zinc-50 selection:bg-zinc-700 selection:text-zinc-50">
        {children}
      </body>
    </html>
  );
}
