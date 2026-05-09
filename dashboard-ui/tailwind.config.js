/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    "../src/dashboard/templates/**/*.html",
    "./src/**/*.css",
  ],
  theme: {
    extend: {
      colors: {
        bg: "#fbfaf6",
        "bg-2": "#f3f1ea",
        paper: "#ffffff",
        ink: "#0d1b2a",
        "ink-2": "#2c3a4b",
        "ink-3": "#6a7280",
        warm: "#e23a72",
        "warm-2": "#ffd23f",
        cool: "#2b6cff",
        "cool-2": "#7a5cff",
        good: "#1fb46a",
        bad: "#e23a3a",
      },
      fontFamily: {
        sans: ['"Geist"', "ui-sans-serif", "system-ui", "sans-serif"],
        mono: ['"Geist Mono"', "ui-monospace", "monospace"],
        hand: ['"Caveat"', "cursive"],
      },
      borderWidth: {
        stroke: "1.25px",
      },
      borderRadius: {
        "r-1": "8px",
        "r-2": "14px",
        "r-3": "20px",
        "r-4": "28px",
      },
      boxShadow: {
        gary: "4px 4px 0 #0d1b2a",
        "gary-sm": "3px 3px 0 #0d1b2a",
        "gary-xs": "2px 2px 0 #0d1b2a",
        "gary-lg": "6px 6px 0 #0d1b2a",
        "gary-warm": "4px 4px 0 #e23a72",
        "gary-good": "4px 4px 0 #1fb46a",
        "gary-cool": "4px 4px 0 #2b6cff",
      },
      letterSpacing: {
        display: "-0.04em",
      },
    },
  },
  plugins: [require("@tailwindcss/forms")],
};
