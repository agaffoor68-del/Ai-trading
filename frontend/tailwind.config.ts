import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: "class",
  content: [
    "./pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        // True Black HDR/OLED
        'true-black': '#000000',
        'card-bg': '#0a0a0a',
        'card-border': '#1a1a1a',
        // Premium Accents - cyan, electric blue, violet, emerald
        'accent-cyan': '#00F0FF',
        'accent-electric-blue': '#00CCFF',
        'accent-violet': '#A855F7',
        'accent-emerald': '#52E78D',
        'accent-sapphire': '#0891B2',
        // Subtle/dimmed variants for glassmorphism
        'accent-cyan-dim': 'rgba(0, 240, 255, 0.15)',
        'accent-blue-dim': 'rgba(0, 204, 255, 0.1)',
        'accent-violet-dim': 'rgba(168, 85, 247, 0.15)',
        'accent-emerald-dim': 'rgba(82, 231, 141, 0.15)',
        // Background layers
        'surface-1': '#121212',
        'surface-2': '#1a1a1a',
        'surface-3': '#222222',
        // Text colors
        'text-primary': '#FFFFFF',
        'text-secondary': '#AAAAAA',
        'text-muted': '#666666',
        'text-dim': '#444444',
        // Border colors
        'glow-border': 'rgba(255, 255, 255, 0.06)',
        'glow-border-hover': 'rgba(0, 240, 255, 0.3)',
        'glass-border': 'rgba(255, 255, 255, 0.08)',
        // Keep existing neon colors for compatibility
        'neon-cyan': '#00F0FF',
        'neon-green': '#00FF66',
        'neon-red': '#FF003C',
        'neon-orange': '#F97316',
        'neon-purple': '#A855F7',
      },
      boxShadow: {
        'glow-cyan': '0 0 20px rgba(0, 240, 255, 0.3), 0 0 40px rgba(0, 240, 255, 0.1)',
        'glow-electric-blue': '0 0 20px rgba(0, 204, 255, 0.3), 0 0 40px rgba(0, 204, 255, 0.1)',
        'glow-violet': '0 0 20px rgba(168, 85, 247, 0.3), 0 0 40px rgba(168, 85, 247, 0.1)',
        'glow-emerald': '0 0 20px rgba(82, 231, 141, 0.3), 0 0 40px rgba(82, 231, 141, 0.1)',
        'glow-sapphire': '0 0 20px rgba(8, 145, 178, 0.3), 0 0 40px rgba(8, 145, 178, 0.1)',
        'inner-glow': 'inset 0 1px 0 rgba(255, 255, 255, 0.05)',
        'panel-shadow': '0 4px 20px rgba(0, 0, 0, 0.4), 0 1px 2px rgba(0, 0, 0, 0.2)',
        'panel-shadow-inset': '0 1px 2px rgba(0, 0, 0, 0.3)',
      },
      borderColor: {
        'glow-border': 'rgba(255, 255, 255, 0.06)',
        'glow-border-hover': 'rgba(0, 240, 255, 0.3)',
        'glass-border': 'rgba(255, 255, 255, 0.08)',
      },
      fontFamily: {
        'display': ['Inter', 'sans-serif'],
        'mono': ['JetBrains Mono', 'Fira Mono', 'monospace'],
      },
      screens: {
        'xs': '480px',
        'sm': '640px',
        'md': '768px',
        'lg': '1024px',
        'xl': '1280px',
        '2xl': '1536px',
      },
    },
  },
};

export default config;
