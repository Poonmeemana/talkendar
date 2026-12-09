import type { Metadata, Viewport } from "next";
import { Noto_Sans_Thai, Schibsted_Grotesk } from "next/font/google";
import { Providers } from "./providers";
import "./globals.css";

// Schibsted Grotesk: sturdy, slightly condensed news grotesk; good tabular figures for times.
const grotesk = Schibsted_Grotesk({ variable: "--font-latin", subsets: ["latin"] });
// The iCloud calendar names are Thai.
const thai = Noto_Sans_Thai({ variable: "--font-thai", subsets: ["thai"] });

export const metadata: Metadata = {
  title: "Talkendar",
  description: "A calendar you talk to",
};

export const viewport: Viewport = { themeColor: "#eef1ec", width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${grotesk.variable} ${thai.variable} h-full antialiased`}>
      <body className="min-h-full flex flex-col">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
