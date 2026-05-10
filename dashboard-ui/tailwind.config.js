/** @type {import('tailwindcss').Config} */
// Gary Design System v3 — Tailwind sync
// Source de vérité : ../landing/design-system/v3/tokens.css + ../DESIGN.md
module.exports = {
  content: [
    "../src/dashboard/templates/**/*.html",
    "./src/**/*.css",
  ],
  theme: {
    extend: {
      colors: {
        // Surfaces
        bg:        "oklch(98.5% 0.004 95)",
        "bg-2":    "oklch(96% 0.006 95)",
        paper:     "oklch(99.5% 0.002 95)",

        // Inks
        ink:       "oklch(22% 0.025 265)",
        "ink-2":   "oklch(45% 0.015 265)",
        "ink-3":   "oklch(62% 0.012 265)",
        "ink-4":   "oklch(78% 0.008 265)",

        // Hairlines
        line:      "oklch(92% 0.006 200)",
        "line-2":  "oklch(88% 0.008 200)",

        // Accent : Gary Mint
        mint:      "oklch(60% 0.16 165)",
        "mint-deep": "oklch(48% 0.15 165)",
        "mint-soft": "oklch(72% 0.13 165)",
        "mint-tint": "oklch(95% 0.04 165)",
        "mint-ink":  "oklch(28% 0.08 165)",

        // Indigo
        indigo:      "oklch(38% 0.12 265)",
        "indigo-deep": "oklch(28% 0.10 265)",
        "indigo-tint": "oklch(94% 0.03 265)",

        // Sémantique
        good:        "oklch(60% 0.16 165)",
        "good-tint": "oklch(95% 0.04 165)",
        warn:        "oklch(72% 0.14 75)",
        "warn-tint": "oklch(95% 0.05 75)",
        bad:         "oklch(58% 0.19 25)",
        "bad-tint":  "oklch(95% 0.04 25)",
        info:        "oklch(60% 0.14 230)",
        "info-tint": "oklch(95% 0.04 230)",

        // Legacy aliases (à migrer progressivement vers les noms v3)
        warm:        "oklch(58% 0.19 25)",         // ex-fuchsia → bad (rouge moderne)
        "warm-2":    "oklch(72% 0.14 75)",         // ex-jaune → warn (orange ambré)
        cool:        "oklch(60% 0.16 165)",        // ex-bleu CTA → mint signature
        "cool-2":    "oklch(38% 0.12 265)",        // ex-violet → indigo
      },
      fontFamily: {
        sans:    ['"Geist"', "ui-sans-serif", "system-ui", "-apple-system", '"Segoe UI"', "sans-serif"],
        // Display = Geist en plus gros + plus de poids (pas de seconde famille)
        display: ['"Geist"', "ui-sans-serif", "system-ui", "sans-serif"],
        mono:    ['"Geist Mono"', "ui-monospace", '"SF Mono"', "Menlo", "monospace"],
        // Legacy alias : font-hand (Caveat banni) → italique du sans
        hand:    ['"Geist"', "ui-sans-serif", "system-ui", "sans-serif"],
      },
      fontSize: {
        xs:           ["12px", { lineHeight: "1.5" }],
        sm:           ["14px", { lineHeight: "1.5" }],
        base:         ["16px", { lineHeight: "1.55" }],
        lead:         ["19px", { lineHeight: "1.5" }],
        h4:           ["19px", { lineHeight: "1.3", letterSpacing: "-0.015em" }],
        h3:           ["24px", { lineHeight: "1.25", letterSpacing: "-0.015em" }],
        h2:           ["30px", { lineHeight: "1.2", letterSpacing: "-0.025em" }],
        h1:           ["38px", { lineHeight: "1.15", letterSpacing: "-0.025em" }],
        "display-m":  ["48px", { lineHeight: "1.1", letterSpacing: "-0.04em" }],
        "display-l":  ["60px", { lineHeight: "1.08", letterSpacing: "-0.04em" }],
        "display-xl": ["76px", { lineHeight: "1.05", letterSpacing: "-0.04em" }],
      },
      letterSpacing: {
        display: "-0.04em",
        h:       "-0.025em",
        "h-sub": "-0.015em",
        "mono-up": "0.06em",
      },
      borderRadius: {
        1:    "6px",
        2:    "10px",
        3:    "16px",
        4:    "24px",
        pill: "9999px",
        // Legacy aliases (rounded-r-1..4)
        "r-1": "6px",
        "r-2": "10px",
        "r-3": "16px",
        "r-4": "24px",
      },
      borderWidth: {
        // Legacy alias : ancien border-stroke 1.25px → 1px
        stroke: "1px",
      },
      boxShadow: {
        // Soft elevations, hue indigo subtil
        "elev-1": "0 1px 2px oklch(22% 0.025 265 / 0.05), 0 1px 1px oklch(22% 0.025 265 / 0.03)",
        "elev-2": "0 4px 8px -2px oklch(22% 0.025 265 / 0.06), 0 1px 2px oklch(22% 0.025 265 / 0.04)",
        "elev-3": "0 12px 24px -8px oklch(22% 0.025 265 / 0.08), 0 4px 8px -4px oklch(22% 0.025 265 / 0.04)",
        "elev-4": "0 32px 64px -16px oklch(22% 0.025 265 / 0.12), 0 8px 16px -8px oklch(22% 0.025 265 / 0.06)",
        focus: "0 0 0 3px oklch(60% 0.16 165 / 0.35)",
        // Legacy alias : ancien shadow-gary flat noir → elev-2 soft
        gary: "0 4px 8px -2px oklch(22% 0.025 265 / 0.06), 0 1px 2px oklch(22% 0.025 265 / 0.04)",
      },
      spacing: {
        // 4px base scale, alignée avec tokens.css
        1:  "4px",
        2:  "8px",
        3:  "12px",
        4:  "16px",
        5:  "24px",
        6:  "32px",
        7:  "48px",
        8:  "64px",
        9:  "96px",
        10: "128px",
      },
      transitionTimingFunction: {
        out: "cubic-bezier(0.22, 1, 0.36, 1)",
        in:  "cubic-bezier(0.64, 0, 0.78, 0)",
      },
      transitionDuration: {
        1: "120ms",
        2: "200ms",
        3: "400ms",
      },
      maxWidth: {
        prose: "68ch",
        container: "1240px",
      },
    },
  },
  plugins: [require("@tailwindcss/forms")],
};
