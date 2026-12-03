import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["Inter", "system-ui", "-apple-system", "Segoe UI", "Roboto", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
      colors: {
        terminal: {
          bg: "#070b14",
          surface: "#0d1322",
          card: "#11192c",
          border: "#1e293b",
          accent: "#10b981",
          amber: "#f59e0b",
          crimson: "#ef4444",
          cyan: "#38bdf8",
        },
      },
    },
  },
  plugins: [],
};

export default config;
