// Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
import path from 'path';
import { defineConfig, type Connect } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import { VitePWA } from 'vite-plugin-pwa';

// VITE_SUPABASE_ANON_KEY is intentionally NOT required here: a missing key
// disables the savings leaderboard at runtime (see src/lib/supabase.ts) rather
// than failing the build, so the package/app stays publishable without it.
// jarvis gui sets the proxy target without exposing an absolute API URL to the
// browser, so requests stay on Vite's origin even on a custom frontend port.
const apiTarget = process.env.FRIDAY_VITE_PROXY_TARGET
  || process.env.OPENJARVIS_VITE_PROXY_TARGET
  || process.env.VITE_API_URL
  || 'http://localhost:8005';

// Keep the landing page out of the app's SPA fallback and its service worker.
const homePath = /^\/(?:landing\/?)?(?=\?|$)/;
const serveHome: Connect.NextHandleFunction = (req, _res, next) => {
  if (req.url) req.url = req.url.replace(homePath, '/landing/index.html');
  next();
};

export default defineConfig({
  resolve: {
    alias: {
      '@': path.resolve(import.meta.dirname, './src'),
    },
  },
  plugins: [
    {
      name: 'friday-home',
      configureServer(server) {
        server.middlewares.use(serveHome);
      },
      configurePreviewServer(server) {
        server.middlewares.use(serveHome);
      },
      transformIndexHtml: {
        order: 'pre',
        handler(html, ctx) {
          // In development the browser resolves relative URLs against /.
          // Production builds already emit absolute URLs for these assets.
          if (ctx.server && ctx.path === '/landing/index.html') {
            return html.replaceAll('="./', '="/landing/');
          }
        },
      },
    },
    react(),
    tailwindcss(),
    VitePWA({
      registerType: 'autoUpdate',
      manifest: {
        name: 'Friday',
        short_name: 'Friday',
        description: 'Friday, your personal AI assistant',
        start_url: '/chat',
        theme_color: '#0b1826',
        background_color: '#0b1826',
        display: 'standalone',
        icons: [
          { src: 'favicon.svg', sizes: 'any', type: 'image/svg+xml' },
          { src: 'pwa-192x192.png', sizes: '192x192', type: 'image/png' },
          { src: 'pwa-512x512.png', sizes: '512x512', type: 'image/png' },
        ],
      },
      workbox: {
        globPatterns: ['**/*.{js,css,html,ico,png,svg}'],
        directoryIndex: null,
        navigateFallbackDenylist: [homePath, /^\/v1\//, /^\/health/, /^\/dashboard/, /^\/api\//],
      },
    }),
  ],
  build: {
    outDir: '../src/friday/server/static',
    emptyOutDir: true,
    // The server's content policy permits same-origin images, including small SVGs.
    assetsInlineLimit: file => file.endsWith('.svg') ? false : undefined,
    // Preserve the Vite 6 browser baseline for existing desktop webviews.
    target: ['es2020', 'edge88', 'firefox78', 'chrome87', 'safari14'],
    rolldownOptions: {
      input: ['index.html', 'landing/index.html'],
      output: {
        codeSplitting: {
          groups: [
            { name: 'react', test: /node_modules[\\/](react|react-dom)[\\/]/ },
            {
              name: 'markdown',
              test: /node_modules[\\/](react-markdown|rehype-highlight|remark-gfm)[\\/]/,
            },
            { name: 'charts', test: /node_modules[\\/]recharts[\\/]/ },
            { name: 'router', test: /node_modules[\\/]react-router[\\/]/ },
          ],
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      // ws: true is required for the /v1/agents/events WebSocket. Without it
      // Vite proxies the HTTP request but not the upgrade, so the socket never
      // opens (no error, no close event, just silence) and every live agent
      // view sits empty in dev while working in a production build.
      '/v1': {
        target: apiTarget,
        changeOrigin: true,
        ws: true,
      },
      '/health': apiTarget,
      '/api': apiTarget,
    },
  },
});
