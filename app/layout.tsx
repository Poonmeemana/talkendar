import type { Metadata, Viewport } from "next";
import { Inter, Noto_Sans_Thai } from "next/font/google";
import { Providers } from "./providers";
import "./globals.css";

// Inter: clean geometric-leaning sans with tabular figures for times.
const inter = Inter({ variable: "--font-latin", subsets: ["latin"] });
// The iCloud calendar names are Thai; Noto Sans Thai matches Inter's weight and x-height.
const thai = Noto_Sans_Thai({ variable: "--font-thai", subsets: ["thai"], weight: ["400", "500", "600", "700"] });

export const metadata: Metadata = {
  title: "Talkendar",
  description: "A calendar you talk to",
};

export const viewport: Viewport = { themeColor: "#f5f7fb", width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${inter.variable} ${thai.variable} h-full antialiased`}>
      <body className="min-h-full flex flex-col">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
