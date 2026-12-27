/** @type {import('tailwindcss').Config} */
module.exports = {
  content: { relative: true, files: [
    "./pages/**/*.{js,ts,jsx,tsx}",
    "./components/**/*.{js,ts,jsx,tsx}",
  ] },
  theme: {
    extend: {
      colors: {
        primary: {
          50: '#fef7f2',
          100: '#fde9e0',
          200: '#fbd4c2',
          300: '#f8b19c',
          400: '#f58674',
          500: '#ed553b',
          600: '#d23d27',
          700: '#a93220',
          800: '#7d2318',
          900: '#51150f',
        },
        secondary: {
          50: '#f0f4f8',
          100: '#dbe6f2',
          200: '#b7d0e4',
          300: '#93bad5',
          400: '#6fa4c7',
          500: '#4a8eb9',
          600: '#346aa8',
          700: '#244978',
          800: '#162c4f',
          900: '#0b132f',
        },
      },
      fontFamily: {
        sans: ['var(--font-inter)', 'system-ui', 'sans-serif'],
      },
    },
  },
  plugins: [],
}