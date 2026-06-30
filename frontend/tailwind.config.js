/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: {
          900: "#0a0e14",
          800: "#0f1520",
          700: "#161d2b",
          600: "#1e2738",
          500: "#2a3548",
          400: "#3a4658",
        },
        long: "#26a69a",
        short: "#ef5350",
        flat: "#78909c",
        amber: "#ffb300",
      },
    },
  },
  plugins: [],
};
