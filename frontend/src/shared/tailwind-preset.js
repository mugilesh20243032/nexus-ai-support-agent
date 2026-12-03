/** Shared Tailwind preset: semantic colours map to the CSS variables in tokens.css. */
const v = (name) => `rgb(var(--${name}) / <alpha-value>)`;

/** @type {import('tailwindcss').Config} */
export default {
  darkMode: ["selector", '[data-theme="dark"]'],
  theme: {
    extend: {
      colors: {
        bg: v("bg"), surface: v("surface"), "surface-2": v("surface-2"), line: v("line"),
        ink: v("ink"), muted: v("muted"), faint: v("faint"),
        nav: v("nav"), "nav-ink": v("nav-ink"), "nav-active": v("nav-active"),
        ok: v("ok"), warn: v("warn"), danger: v("danger"), info: v("info"), pending: v("pending"),
        accent: v("accent"), "accent-ink": v("accent-ink"),
      },
      borderRadius: { DEFAULT: "var(--radius)", lg: "calc(var(--radius) + 2px)", xl: "calc(var(--radius) + 6px)" },
      boxShadow: { sm: "var(--shadow-sm)", md: "var(--shadow-md)" },
      fontFamily: {
        sans: ["Inter", "ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "Roboto", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
      fontSize: { "2xs": ["0.6875rem", { lineHeight: "1rem" }] },
    },
  },
};
