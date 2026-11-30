import type { Metadata } from 'next';
import { Inter, Space_Grotesk, JetBrains_Mono } from 'next/font/google';
import './globals.css';
import { SidebarProvider } from '@/components/Sidebar';

// next/font self-hosts these at build time - no <link> tags, no layout shift.
// The CSS variables below are consumed by fontFamily in tailwind.config.js.
const inter = Inter({
  subsets: ['latin'],
  variable: '--font-inter',
  display: 'swap',
});

const spaceGrotesk = Space_Grotesk({
  subsets: ['latin'],
  variable: '--font-space-grotesk',
  display: 'swap',
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ['latin'],
  variable: '--font-jetbrains-mono',
  display: 'swap',
});

export const metadata: Metadata = {
  title: 'AlphaTradePro - Autonomous Options Trading Platform',
  description: 'Professional algorithmic trading dashboard with AI signals, options chain, and risk management',
  icons: { icon: '/icon.svg' },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html
      lang="en"
      className={`scroll-smooth ${inter.variable} ${spaceGrotesk.variable} ${jetbrainsMono.variable}`}
    >
      <body className="bg-crypto-bg text-white min-h-screen overflow-x-hidden font-sans antialiased">
        <SidebarProvider>
          <div className="relative min-h-screen">
            {children}
          </div>
        </SidebarProvider>
      </body>
    </html>
  );
}
