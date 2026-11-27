<template>
  <aside class="chat-drawer" :class="{ open: chatOpen }" :inert="!chatOpen" :aria-hidden="!chatOpen" aria-label="Agent 助手">
    <header class="drawer-head">
      <div>
        <span class="eyebrow">AGENT</span>
        <h2>Agent 助手</h2>
      </div>
      <button class="icon-btn" @click="closeChat" aria-label="关闭Agent 助手"><app-icon name="x" :size="17" /></button>
    </header>

    <div ref="chatBodyRef" class="chat-body">
      <p v-if="contextNote" class="chat-foot">{{ contextNote }}</p>
      <div v-for="(m, i) in chatMessages" :key="i" class="chat-msg" :class="m.role">
        <div class="chat-avatar"><app-icon :name="m.role === 'user' ? 'chat' : 'leaf'" :size="15" /></div>
        <div class="chat-bubble" :class="{ error: m.error }">
          <p v-if="m.pending" class="chat-progress" role="status">{{ m.progress }}</p>
          <details v-if="m.thinking" class="chat-thinking" :open="m.pending">
            <summary>模型推理摘要</summary>
            <pre>{{ m.thinking }}</pre>
          </details>
          <MarkdownView v-if="m.role === 'assistant' && m.text" :text="m.text" />
          <div v-else-if="m.role === 'user'" class="chat-text">{{ m.text }}</div>
        </div>
      </div>
    </div>

    <div class="chat-input-wrap">
      <textarea
        v-model="chatInput"
        placeholder="例如：S04 的主要限制是什么？"
        @keydown.enter.exact.prevent="sendChat"
      ></textarea>
      <button class="chat-send" :disabled="chatLoading || !chatInput.trim()" @click="sendChat" aria-label="发送">
        <app-icon name="arrowRight" :size="16" />
      </button>
    </div>
    <div class="chat-foot">回答仅供课程情景分析参考</div>
  </aside>
</template>

<script setup>
import { nextTick, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useCaseStore } from '@/stores/useCaseStore'
import MarkdownView from '@/components/MarkdownView.vue'

defineProps({ contextNote: { type: String, default: '' } })

const store = useCaseStore()
const { chatOpen, chatMessages, chatLoading, chatInput } = storeToRefs(store)
const { closeChat, sendChat } = store

const chatBodyRef = ref(null)

const scrollBottom = () => {
  nextTick(() => {
    if (chatBodyRef.value) chatBodyRef.value.scrollTop = chatBodyRef.value.scrollHeight
  })
}

watch(() => chatMessages.value.length, scrollBottom, { flush: 'post' })
watch(
  () => [chatMessages.value.at(-1)?.thinking, chatMessages.value.at(-1)?.text],
  () => {
    const body = chatBodyRef.value
    if (body && body.scrollHeight - body.scrollTop - body.clientHeight < 90) scrollBottom()
  },
  { flush: 'pre' },
)
</script>
