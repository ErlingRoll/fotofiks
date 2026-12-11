import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
import devServer from './scripts/dev-server.json'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: devServer.host,
    proxy: { '/api': `http://${devServer.host}:${devServer.backendPort}` },
  },
})
