<template>
  <div ref="widget" class="home-chat">
    <button v-if="!chatOpen" ref="launcher" type="button" class="agent-fab"
      title="打开 Agent 助手" aria-label="打开 Agent 助手" @click="openChat">
      <app-icon name="chat" :size="23" />
    </button>
    <template v-else>
      <button type="button" class="drawer-scrim chat-scrim" tabindex="-1"
        aria-label="关闭对话遮罩" @click="closeChat"></button>
      <ChatDrawer context-note="每次发送都会附带首页最新的参数和水盐结果。" />
    </template>
  </div>
</template>

<script setup>
import { nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import ChatDrawer from '@/components/ChatDrawer.vue'
import { useCaseStore } from '@/stores/useCaseStore'

const store = useCaseStore()
const { chatOpen } = storeToRefs(store)
const { openChat, closeChat } = store

const widget = ref(null)
const launcher = ref(null)
function onEscape(event) {
  if (event.key === 'Escape' && chatOpen.value) closeChat()
}
onMounted(() => window.addEventListener('keydown', onEscape))
onUnmounted(() => window.removeEventListener('keydown', onEscape))
watch(chatOpen, async open => {
  await nextTick()
  if (open) widget.value?.querySelector('textarea')?.focus()
  else launcher.value?.focus()
})
</script>
