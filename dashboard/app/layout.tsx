import type { Metadata, Viewport } from "next";
import "@fontsource-variable/public-sans/index.css";
import "@fontsource/ibm-plex-mono/latin-400.css";
import "@fontsource/ibm-plex-mono/latin-500.css";
import "@xyflow/react/dist/style.css";
import "./globals.css";
import { Shell } from "@/components/shell";
import { TooltipProvider } from "@/components/ui/tooltip";

export const metadata: Metadata = {
  title: { default: "Change Blindspot", template: "%s · Change Blindspot" },
  description: "What a code change can affect, before you make it.",
};
export const viewport: Viewport = { width: "device-width", initialScale: 1 };

// Runs before the first paint, so that the light theme does not flash dark.
const theme = `try{if(localStorage.theme==="light")document.documentElement.classList.remove("dark")}catch{}`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark" suppressHydrationWarning>
      <body>
        <script dangerouslySetInnerHTML={{ __html: theme }} />
        <TooltipProvider delayDuration={300}>
          <Shell>{children}</Shell>
        </TooltipProvider>
      </body>
    </html>
  );
}
