import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./app/**/*.{ts,tsx}",
    "./components/**/*.{ts,tsx}",
    "./lib/**/*.{ts,tsx}",
  ],
  theme: {
    extend: {
      fontFamily: {
        display: ["var(--font-display)", "sans-serif"],
        sans: ["var(--font-sans)", "sans-serif"],
        mono: ["var(--font-mono)", "monospace"],
      },
      colors: {
        // semantic tokens (light theme, from globals.css)
        paper: "var(--paper)",
        surface: "var(--surface)",
        "surface-2": "var(--surface-2)",
        line: "var(--border)",
        "line-strong": "var(--border-strong)",
        ink: "var(--ink)",
        "text-2": "var(--text-2)",
        muted: "var(--muted)",
        // Shunya sky (secondary accent) — slightly muted for the calm canvas
        brand: {
          DEFAULT: "#1592cf",
          50: "#eaf5fb",
          100: "#d2ebf7",
          200: "#a9d9f0",
          300: "#6fbfe8",
          400: "#37a3dd",
          500: "#1592cf",
          600: "#0e77ac",
          700: "#0c6390",
          800: "#0e5273",
          900: "#114560",
        },
        // Shunya leaf (the lead accent + success) — calm forest greens
        leaf: {
          DEFAULT: "#38a340",
          50: "#e9f6ea",
          100: "#d3efd5",
          200: "#aae0af",
          300: "#77cc7f",
          400: "#4fb857",
          500: "#38a340",
          600: "#2c8a34",
          700: "#226e2a",
          800: "#1d5c24",
          900: "#184c1f",
        },
      },
      boxShadow: {
        card: "0 1px 2px rgba(16,32,46,0.04), 0 1px 3px rgba(16,32,46,0.06)",
        "card-hover": "0 4px 12px rgba(16,32,46,0.08), 0 2px 4px rgba(16,32,46,0.05)",
        pop: "0 12px 32px rgba(16,32,46,0.12)",
      },
    },
  },
  plugins: [],
};

export default config;
