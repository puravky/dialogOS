import type { Metadata } from "next";
import { BookOpen } from "lucide-react";
import "./globals.css";

export const metadata: Metadata = {
  title: "dialogOS | Research workspace",
  description: "Keep research questions and conversations together.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body>
        <header><BookOpen size={30} />dialogOS</header>
        {children}
      </body>
    </html>
  );
}
