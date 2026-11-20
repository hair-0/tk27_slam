import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

// `npm run dev` proxies the API to a server started with `ros2 run map_studio server`.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': { target: 'http://localhost:9080', ws: true } } },
  build: { outDir: 'dist', emptyOutDir: true },
  test: { environment: 'node' },
});
