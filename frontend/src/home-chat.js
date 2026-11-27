import { createApp } from 'vue'
import { createPinia } from 'pinia'
import HomeChat from '@/components/HomeChat.vue'
import AppIcon from '@/components/AppIcon.vue'
import theme from '@/styles/workspace-theme.css?inline'
import workbenchStyles from '@/styles/global.css?inline'

const host = document.getElementById('soil-home-chat')
const shadow = host.attachShadow({ mode: 'open' })
const styles = document.createElement('style')
styles.textContent = theme + '\n' + workbenchStyles.replace(/^:root\s*\{/m, ':host {')
  + '\n.home-chat { font-family: var(--font-sans); line-height: 1.5; }'
  + '\n.chat-scrim { border: 0; padding: 0; }'
const mount = document.createElement('div')
shadow.append(styles, mount)

const app = createApp(HomeChat)
app.use(createPinia())
app.component('app-icon', AppIcon)
app.mount(mount)
