import type { Config } from "tailwindcss";

const v = (n: string) => `var(--${n})`;
const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        primary: { DEFAULT: v("color-primary"), light: v("color-primary-light"), soft: v("color-primary-soft"), strong: v("color-primary-strong") },
        sage: { DEFAULT: v("color-sage"), light: v("color-sage-light"), strong: v("color-sage-strong") },
        cream: v("color-cream"), canvas: v("color-background"), surface: v("color-surface"),
        fg: v("color-fg"), muted: v("color-muted"), line: v("color-border"), focus: v("color-focus"),
        ok: { DEFAULT: v("color-success"), bg: v("color-success-bg") },
        warn: { DEFAULT: v("color-warning"), bg: v("color-warning-bg") },
        err: { DEFAULT: v("color-error"), bg: v("color-error-bg") },
        info: { DEFAULT: v("color-info"), bg: v("color-info-bg") },
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "sans-serif"],
        display: ["DM Sans", "Inter", "system-ui", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "Consolas", "monospace"],
      },
      borderRadius: { card: "14px" },
      boxShadow: { soft: "0 1px 2px rgba(43,58,66,.05), 0 4px 16px rgba(43,58,66,.04)" },
    },
  },
  plugins: [],
};
export default config;
