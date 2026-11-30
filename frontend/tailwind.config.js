/** @type {import('tailwindcss').Config} */
//
// ACTIVE CONFIG.
// Tailwind resolves tailwind.config.js before tailwind.config.ts, so this file
// is the one that actually applies. Every legacy token name is kept below and
// only its VALUE is remapped, so existing components keep compiling without
// renaming a single class.
//
module.exports = {
  content: [
    './app/**/*.{js,ts,jsx,tsx,mdx}',
    './components/**/*.{js,ts,jsx,tsx,mdx}',
    './pages/**/*.{js,ts,jsx,tsx,mdx}',
  ],
  theme: {
    extend: {
      colors: {
        // ============ CRYPTO PLATFORM PALETTE ============
        'crypto-bg': '#0B0E14', // page background
        'crypto-surface': '#12141F', // panels / cards
        'crypto-surface-2': '#191C2B', // raised panels, inputs
        'crypto-surface-3': '#212436', // hover states
        'crypto-purple': '#8B5CF6', // primary accent
        'crypto-purple-bright': '#A78BFA',
        'crypto-blue': '#3B82F6', // secondary accent
        'crypto-blue-bright': '#60A5FA',

        // ============ LEGACY NAMES, REMAPPED VALUES ============
        // Backgrounds
        'true-black': '#0B0E14',
        'card-bg': '#12141F', // hex, so bg-card-bg/80 still works
        'card-border': 'rgba(139, 92, 246, 0.16)',
        'surface-1': '#0F1119',
        'surface-2': '#12141F',
        'surface-3': '#191C2B',

        // Accents
        'accent-cyan': '#3B82F6',
        'accent-electric-blue': '#60A5FA',
        'accent-violet': '#8B5CF6',
        'accent-emerald': '#34D399',
        'accent-sapphire': '#2563EB',
        'accent-cyan-dim': 'rgba(59, 130, 246, 0.15)',
        'accent-blue-dim': 'rgba(59, 130, 246, 0.10)',
        'accent-violet-dim': 'rgba(139, 92, 246, 0.15)',
        'accent-emerald-dim': 'rgba(52, 211, 153, 0.15)',

        // Neon aliases (these were MISSING from the active config, which is why
        // .btn-primary / .input-field / .status-dot were dropped from the build)
        'neon-cyan': '#3B82F6',
        'neon-green': '#34D399',
        'neon-red': '#F43F5E',
        'neon-orange': '#F59E0B',
        'neon-purple': '#8B5CF6',

        // Text - bright, never faded
        'text-primary': '#FFFFFF',
        'text-secondary': '#A1A1AA',
        'text-muted': '#A1A1AA',
        'text-dim': '#8B8B99',

        // Borders
        'glow-border': 'rgba(139, 92, 246, 0.16)',
        'glow-border-hover': 'rgba(139, 92, 246, 0.45)',
        'glass-border': 'rgba(139, 92, 246, 0.22)',
      },

      fontFamily: {
        // Wired to next/font CSS variables in app/layout.tsx
        sans: ['var(--font-inter)', 'Inter', 'system-ui', 'sans-serif'],
        display: ['var(--font-space-grotesk)', 'Space Grotesk', 'var(--font-inter)', 'sans-serif'],
        mono: ['var(--font-jetbrains-mono)', 'JetBrains Mono', 'ui-monospace', 'monospace'],
      },

      backgroundImage: {
        'crypto-gradient': 'linear-gradient(135deg, #8B5CF6 0%, #3B82F6 100%)',
        'crypto-radial':
          'radial-gradient(1000px 500px at 50% -10%, rgba(139, 92, 246, 0.16), transparent 70%)',
      },

      boxShadow: {
        'glow-cyan': '0 0 20px rgba(59, 130, 246, 0.35), 0 0 40px rgba(59, 130, 246, 0.12)',
        'glow-electric-blue':
          '0 0 20px rgba(96, 165, 250, 0.35), 0 0 40px rgba(96, 165, 250, 0.12)',
        'glow-violet': '0 0 20px rgba(139, 92, 246, 0.35), 0 0 40px rgba(139, 92, 246, 0.12)',
        'glow-purple': '0 0 20px rgba(139, 92, 246, 0.35), 0 0 40px rgba(139, 92, 246, 0.12)',
        'glow-emerald': '0 0 20px rgba(52, 211, 153, 0.35), 0 0 40px rgba(52, 211, 153, 0.12)',
        'glow-sapphire': '0 0 20px rgba(37, 99, 235, 0.35), 0 0 40px rgba(37, 99, 235, 0.12)',
        'inner-glow': 'inset 0 1px 0 rgba(255, 255, 255, 0.05)',
        'panel-shadow':
          '0 8px 32px rgba(0, 0, 0, 0.55), 0 1px 2px rgba(0, 0, 0, 0.3), inset 0 1px 0 rgba(255, 255, 255, 0.04)',
        'panel-shadow-inset': '0 1px 2px rgba(0, 0, 0, 0.3)',
      },

      borderColor: {
        'glow-border': 'rgba(139, 92, 246, 0.16)',
        'glow-border-hover': 'rgba(139, 92, 246, 0.45)',
        'glass-border': 'rgba(139, 92, 246, 0.22)',
      },

      screens: {
        xs: '480px',
        sm: '640px',
        md: '768px',
        lg: '1024px',
        xl: '1280px',
        '2xl': '1536px',
      },
    },
  },
  plugins: [],
};
