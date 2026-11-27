import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { fileURLToPath, URL } from 'node:url'

const homeSource = fileURLToPath(new URL('../soil-agent.html', import.meta.url))
const homeEntry = fileURLToPath(new URL('./index.html', import.meta.url))
const agentEntry = fileURLToPath(new URL('./agent.html', import.meta.url))

export default defineConfig({
  plugins: [
    vue(),
    {
      name: 'soil-agent-homepage',
      transformIndexHtml: {
        order: 'pre',
        handler(html, context) {
          if (resolve(context.filename) !== homeEntry) return html
          const source = readFileSync(homeSource, 'utf8')
          return source.replace(
            '<header class="topbar">',
            '<header class="topbar workspace-header">',
          ).replace(
            '<div class="brand">',
            '<div class="workspace-brand">',
          ).replace(
            '<h1>盐碱化耕地土壤健康诊断与精准改良智能体</h1>',
            '<h1>盐碱地精准改良</h1>',
          ).replace(
            '<div class="logo" aria-hidden="true">S</div>',
            '<img src="/soil-brand.png" width="38" height="38" alt="">',
          ).replace(
            /(<div class="mode-switch"[^>]*>[\s\S]*?<\/div>)/,
            '<div class="workspace-actions no-print">$1'
              + '<nav class="workspace-switch" aria-label="工作台切换">'
              + '<a href="./" aria-current="page">诊断工作台</a>'
              + '<a href="./agent.html">Agent 工作台</a></nav></div>',
          ).replace(
            '<main>',
            '<main class="diagnostic-main">'
              + '<nav class="diagnostic-jumps no-print" aria-label="诊断区块">'
              + '<a href="#h-diag">地块诊断</a><a href="#h-water">水盐核算</a>'
              + '<a href="#h-scheme">改良路线</a><a href="#h-cost">投入清单</a></nav>',
          ).replace(
            '<div class="scheme-grid" id="schemeGrid"></div>',
            '<div id="soil-analysis" class="soil-analysis"></div>'
              + '<div class="scheme-grid" id="schemeGrid"></div>',
          ).replace(
            '</body>',
            '<div id="soil-home-chat" class="no-print"></div>\n'
              + '<script type="module" src="/src/home-chat.js"></script>\n'
              + '<script type="module" src="/src/home-analysis.js"></script>\n'
              + '<script type="module" src="/src/home-workspace.js"></script>\n</body>',
          )
        },
      },
    },
  ],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: false,
      },
    },
  },
  preview: {
    port: 4173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: false,
      },
    },
  },
  build: {
    rollupOptions: {
      input: [homeEntry, agentEntry],
      output: {
        manualChunks(id) {
          if (id.includes('node_modules/echarts') || id.includes('node_modules/zrender')) return 'echarts'
          if (id.includes('node_modules/element-plus')) return 'element'
          if (id.includes('node_modules/vue') || id.includes('node_modules/pinia')) return 'vue'
        },
      },
    },
  },
})
