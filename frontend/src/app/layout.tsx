import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import { RefreshCoordinatorProvider } from "@/lib/refreshCoordinator";
import "./globals.css";

const geistSans = localFont({
  src: "./fonts/GeistVF.woff",
  variable: "--font-geist-sans",
  weight: "100 900",
});
const geistMono = localFont({
  src: "./fonts/GeistMonoVF.woff",
  variable: "--font-geist-mono",
  weight: "100 900",
});

export const metadata: Metadata = {
  title: "FinOps Platform — Infrastructure & Cost Intelligence",
  description:
    "Understand your infrastructure. Optimize your costs. Engineer what comes next. AI-powered cloud architecture generation, live resource hierarchy discovery, and deterministic multi-cloud cost intelligence.",
  manifest: "/manifest.webmanifest",
  appleWebApp: {
    capable: true,
    title: "FinOps",
    statusBarStyle: "default",
  },
  icons: {
    icon: "/icons/icon-192.png",
    apple: "/icons/apple-touch-icon.png",
  },
  openGraph: {
    title: "FinOps Platform",
    description:
      "Understand your infrastructure. Optimize your costs. Engineer what comes next.",
    type: "website",
  },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: "#0F172A",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body
        className={`${geistSans.variable} ${geistMono.variable} antialiased`}
      >
        <RefreshCoordinatorProvider>{children}</RefreshCoordinatorProvider>
      </body>
    </html>
  );
}
