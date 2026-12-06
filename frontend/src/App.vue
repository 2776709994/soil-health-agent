<template>
  <div class="app-shell agent-mode">
    <WorkspaceHeader v-if="inAgentWorkspace" agent @open-agent="store.openAgent()" />
    <AppSidebar v-if="inAgentWorkspace" :settings-available="settingsAvailable" />
    <main v-if="inAgentWorkspace" ref="main" class="main">
      <AgentPanel v-show="activeTab === 'agent'" />
      <AgentRecords v-if="activeTab === 'records'" />
      <AgentLibrary v-if="activeTab === 'library'" />
      <ProviderSettings v-if="activeTab === 'settings' && settingsAvailable" />
    </main>

    <transition name="fade">
      <div v-if="chatOpen" class="drawer-scrim" @click="closeChat"></div>
    </transition>
    <ChatDrawer />
    <SourceDrawer />
    <TestPlanDialog />
    <ArtifactDialog />
    <button v-if="!inAgentWorkspace && !chatOpen" class="agent-fab" title="打开 Agent 助手" aria-label="打开 Agent 助手" @click="openChat">
      <app-icon name="chat" :size="23" />
    </button>
  </div>
</template>

<script setup>
import { computed, defineAsyncComponent, onMounted, onUnmounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useCaseStore } from '@/stores/useCaseStore'
import WorkspaceHeader from '@/components/WorkspaceHeader.vue'
import AppSidebar from '@/components/AppSidebar.vue'
import ChatDrawer from '@/components/ChatDrawer.vue'
import SourceDrawer from '@/components/SourceDrawer.vue'
import TestPlanDialog from '@/components/TestPlanDialog.vue'
import AgentPanel from '@/components/AgentPanel.vue'
import AgentRecords from '@/components/AgentRecords.vue'
import ProviderSettings from '@/components/ProviderSettings.vue'
import ArtifactDialog from '@/components/ArtifactDialog.vue'

const AgentLibrary = defineAsyncComponent(() => import('@/components/AgentLibrary.vue'))
const agentTabs = new Set(['agent', 'records', 'library', 'settings'])
const store = useCaseStore()
const { activeTab, chatOpen } = storeToRefs(store)
const { closeChat, openChat } = store
const isAgentEntry = window.location.pathname.endsWith('/agent.html')
const main = ref(null)
const settingsAvailable = ['127.0.0.1', 'localhost', '[::1]'].includes(window.location.hostname)
const inAgentWorkspace = computed(() => agentTabs.has(activeTab.value))

function restoreAgentTab() {
  const tab = window.location.hash.slice(1)
  if (tab === 'settings' && !settingsAvailable) store.openAgent()
  else if (agentTabs.has(tab) && tab !== 'agent') store.switchTab(tab)
  else if (activeTab.value !== 'agent') store.openAgent()
}

watch(activeTab, tab => {
  if (isAgentEntry && tab === 'overview') {
    window.location.assign(new URL('./', window.location.href))
    return
  }
  if (isAgentEntry && agentTabs.has(tab)) {
    const hash = tab === 'agent' ? '' : `#${tab}`
    if (window.location.hash !== hash) window.location.hash = hash
  }
  main.value?.scrollTo(0, 0)
  window.scrollTo(0, 0)
})

function onKey(event) {
  if (event.key !== 'Escape' || event.target?.closest?.('.el-dialog')) return
  closeChat()
  store.sourceOpen = false
  store.testPlanOpen = false
}

onMounted(() => {
  if (isAgentEntry) {
    restoreAgentTab()
    window.addEventListener('hashchange', restoreAgentTab)
  }
  window.addEventListener('keydown', onKey)
})
onUnmounted(() => {
  window.removeEventListener('keydown', onKey)
  window.removeEventListener('hashchange', restoreAgentTab)
})
</script>

<style scoped>
.app-shell.soil-mode {
  display: block;
  height: auto;
  min-height: 100dvh;
  overflow: visible;
}

@media print {
  .soil-mode :deep(.agent-fab),
  .soil-mode :deep(.chat-drawer),
  .soil-mode :deep(.drawer-scrim) {
    display: none !important;
  }
}
</style>
