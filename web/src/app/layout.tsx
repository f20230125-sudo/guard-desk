import type { Metadata } from "next";
import { Hubot_Sans, Martian_Mono, Mona_Sans } from "next/font/google";
import { Header } from "@/components/Header";
import { SoundPrompt } from "@/components/SoundPrompt";
import { LiveProvider } from "@/lib/live";
import { VoiceProvider } from "@/lib/voice";
import "./globals.css";

const hubot = Hubot_Sans({ variable: "--font-hubot", subsets: ["latin"] });
const mona = Mona_Sans({ variable: "--font-mona", subsets: ["latin"] });
const martian = Martian_Mono({ variable: "--font-martian", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "Guard Desk",
  description: "Five agents watch the advisories for my repositories' dependencies, decide whether I am really affected, test the fix, and open a pull request only after I approve.",
};

// Runs while the HTML is parsed, so a saved theme applies before the first paint.
const THEME_SCRIPT = `(function(){try{var t=localStorage.getItem("desk-theme");if(t==="light"||t==="dark")document.documentElement.setAttribute("data-theme",t)}catch(e){}})()`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${hubot.variable} ${mona.variable} ${martian.variable}`} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body>
        <LiveProvider>
          <VoiceProvider>
            <Header />
            <main className="mx-auto max-w-[1240px] px-4 pb-24 pt-8 sm:px-8">{children}</main>
            <SoundPrompt />
          </VoiceProvider>
        </LiveProvider>
      </body>
    </html>
  );
}
