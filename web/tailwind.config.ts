import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: "#0f172a",
        accent: "#0ea5e9",
        soft: "#e2e8f0",
      },
    },
  },
  plugins: [],
};

export default config;
