import { defineConfig, type PreviewServer, type ViteDevServer } from 'vite';

// The optional standalone previews serve only the marketing page.
function linkLocalApp(server: ViteDevServer | PreviewServer) {
  server.middlewares.use('/chat', (_req, res) => {
    res.writeHead(302, { Location: 'http://localhost:5173/chat' });
    res.end();
  });
}

export default defineConfig({
  plugins: [{
    name: 'friday-local-chat',
    configureServer: linkLocalApp,
    configurePreviewServer: linkLocalApp,
  }],
});
