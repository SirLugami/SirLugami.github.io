/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react'
import { defineConfig, type Plugin } from 'vite'

/**
 * Restrictive CSP for the built site: nothing is loaded from or sent to other
 * origins, so a locally imported graph cannot leave the browser. Skipped in dev
 * because hot reloading needs inline scripts and a websocket.
 */
function contentSecurityPolicy(): Plugin {
  const policy = [
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "connect-src 'self'",
    "worker-src 'self' blob:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'none'",
  ].join('; ')

  return {
    name: 'content-security-policy',
    apply: 'build',
    // Right after <meta charset>, so it governs every resource that follows.
    transformIndexHtml: (html) => {
      const tag = `<meta http-equiv="Content-Security-Policy" content="${policy}" />`
      const result = html.replace(/<meta charset="[^"]*"\s*\/?>/i, (charset) => `${charset}\n    ${tag}`)
      if (result === html) throw new Error('index.html needs a <meta charset> for the CSP to be injected after')
      return result
    },
  }
}

export default defineConfig({
  // A user site (https://<user>.github.io/) is served from the domain root.
  base: '/',
  // Local dev/preview only: let the Arena sandbox preview host load the page.
  server: { allowedHosts: ['.e2b.app'] },
  preview: { allowedHosts: ['.e2b.app'] },
  plugins: [react(), contentSecurityPolicy()],
  build: {
    target: 'es2022',
    rolldownOptions: {
      output: {
        // Libraries change rarely; separate chunks stay cached across deploys.
        codeSplitting: {
          groups: [
            { name: 'cytoscape', test: /node_modules[\\/]cytoscape/ },
            { name: 'react', test: /node_modules[\\/](react|react-dom|scheduler)[\\/]/ },
          ],
        },
      },
    },
  },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.{ts,tsx}'],
  },
})
