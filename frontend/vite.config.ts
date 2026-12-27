import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

export default defineConfig({
  plugins: [react(), tailwindcss(), {
    name: 'slushay-app-shell',
    apply: 'build',
    enforce: 'post',
    generateBundle(_, bundle) {
      const worker = readFileSync('sw.js', 'utf8');
      const assets = Object.keys(bundle).filter(name => /\.(js|css|woff2)$/.test(name));
      const icons = ['manifest.webmanifest', 'apple-touch-icon.png', 'slushay-192.png',
        'slushay-512.png', 'slushay-maskable.png'];
      const files = ['/', ...assets.concat(icons).map(name => '/' + name)];
      const hash = createHash('sha256').update(worker).update(files.join(','));
      const html = bundle['index.html'];
      if (html?.type === 'asset') hash.update(html.source);
      for (const icon of icons) hash.update(readFileSync('public/' + icon));
      const cacheName = 'slushay-shell-' + hash.digest('hex').slice(0, 16);
      this.emitFile({ type: 'asset', fileName: 'sw.js',
        source: worker.replace('__SLUSHAY_SHELL__', JSON.stringify({ cacheName, files })) });
    },
  }],
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes('node_modules')) return undefined;
          if (id.includes('lucide-react')) return 'vendor-icons';
          if (id.includes('@capacitor/')) return 'vendor-capacitor';
          if (id.includes('/react/') || id.includes('/react-dom/') || id.includes('/scheduler/')
              || id.includes('\\react\\') || id.includes('\\react-dom\\') || id.includes('\\scheduler\\')) {
            return 'vendor-react';
          }
          return undefined;
        },
      },
    },
  },
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8765',
        changeOrigin: true,
      },
    },
  },
});
