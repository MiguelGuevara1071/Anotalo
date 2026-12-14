import { defineConfig } from 'astro/config';

import tailwindcss from '@tailwindcss/vite';

// Sitio estático: se publica en Amplify Hosting conectado al repositorio.
export default defineConfig({
  output: 'static',

  vite: {
    plugins: [tailwindcss()],
  },
});