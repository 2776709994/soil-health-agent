<template>
  <section class="agent-workspace">
    <header class="agent-head">
      <div>
        <h1>Agent 助手</h1>
        <p>{{ homeScenario ? '来自诊断首页 · ' + scenarioLabel(homeScenario) : '当前使用第五组报告基准情景' }}</p>
      </div>
      <div class="agent-actions">
        <span class="agent-head-meta">{{ toolCount }} 次工具调用</span>
        <span class="agent-status" :class="statusClass">{{ agentStatus }}</span>
        <el-button class="btn-ghost" :disabled="exporting" @click="exportPlan">导出两年方案</el-button>
        <el-button class="btn-ghost" @click="newAgentTask">新任务</el-button>
        <el-button v-if="agentRunning" class="btn-danger" @click="cancelAgent">停止</el-button>
      </div>
    </header>

    <p v-if="exportStatus" class="workspace-hint" role="status">{{ exportStatus }}</p>

    <div class="agent-main" :style="gridStyle">
      <aside class="agent-pane" :class="{ collapsed: historyCollapsed }">
        <template v-if="!historyCollapsed">
          <header class="pane-head">
            <span>历史会话</span>
            <div class="pane-actions">
              <button class="pane-link" @click="loadAgentSessions">刷新</button>
              <button class="pane-icon" title="收起历史" @click="historyCollapsed = true">‹</button>
            </div>
          </header>
          <div class="pane-scroll">
            <div v-if="!agentSessions.length" class="agent-empty-side">还没有历史会话。</div>
            <div
              v-for="s in agentSessions"
              :key="s.id"
              class="session-row"
              :class="{ active: s.id === agentCurrentKey }"
              @click="selectAgentSession(s.id)"
            >
              <div class="session-main">
                <div class="session-title">{{ s.title }}</div>
                <div class="session-meta">{{ formatTime(s.updatedAt) }} · {{ s.status || '—' }}</div>
              </div>
              <button class="session-del" title="删除会话" @click.stop="deleteAgentSession(s.id)">×</button>
            </div>
          </div>
        </template>
        <button v-else class="pane-rail" title="展开历史" @click="historyCollapsed = false">
          <app-icon name="history" :size="16" />
          <span>历史</span>
        </button>
      </aside>

      <div class="agent-chat-pane">
        <section class="agent-thread card">
          <div ref="threadRef" class="agent-thread-scroll">
            <div v-if="!agentMessages.length" class="agent-empty">
              <div class="agent-empty-icon"><app-icon name="flask" :size="26" /></div>
              <h3>你想分析什么？</h3>
              <p>可以查询报告里的计算口径，也可以让 Agent 核算或生成文件。</p>
              <div class="agent-suggestions">
                <button
                  v-for="s in suggestions"
                  :key="s"
                  class="agent-suggestion"
                  @click="runSuggestion(s)"
                >
                  {{ s }}
                </button>
              </div>
            </div>

            <div v-for="(m, i) in agentMessages" :key="i" class="agent-item">
              <div v-if="m.kind === 'user'" class="agent-user">
                <span class="agent-role">你</span>
                <div class="agent-user-text">{{ m.text }}</div>
              </div>

              <details v-else-if="m.kind === 'thinking'" class="agent-thinking" :open="agentRunning && m.turnId === agentTaskId && m.streaming">
                <summary><app-icon name="activity" :size="13" /> 推理摘要</summary>
                <pre>{{ m.text }}</pre>
              </details>

              <div v-else-if="m.kind === 'final'" class="agent-final">
                <header><app-icon name="check" :size="15" /> 最终答案</header>
                <MarkdownView :text="m.text" />
              </div>

              <div v-else-if="m.kind === 'text'" class="agent-text">
                <app-icon name="chat" :size="14" />
                <MarkdownView :text="m.text" />
              </div>

              <div v-else-if="m.kind === 'tool'" class="agent-tool">
                <header>
                  <span class="tool-name"><app-icon name="layers" :size="14" /> {{ m.tool }}</span>
                  <span class="cell-tag" :class="m.status === 'completed' ? 'tag-green' : m.status === 'error' ? 'tag-red' : 'tag-amber'">
                    {{ m.status === 'completed' ? '完成' : m.status === 'error' ? '失败' : '执行中' }}
                  </span>
                </header>
                <details>
                  <summary>输入 / 结果</summary>
                  <pre class="tool-input">{{ JSON.stringify(m.input, null, 2) }}</pre>
                  <pre v-if="m.result" class="tool-result">{{ m.result }}</pre>
                </details>
              </div>
            </div>

            <div v-if="agentRunning" class="agent-running">
              <span class="typing"><span></span><span></span><span></span></span>
              {{ agentStatus }}…
            </div>

            <div v-if="agentError" class="agent-error">
              <app-icon name="alert" :size="15" />
              {{ agentError }}
            </div>

          </div>
        </section>

        <div class="agent-composer card">
          <textarea
            v-model="agentPrompt"
            placeholder="例如：按第五组报告，比较四条路线的适用条件"
            @keydown.enter.exact.prevent="submit"
          ></textarea>
          <button class="chat-send" :disabled="agentRunning || !agentPrompt.trim()" @click="submit" aria-label="发送任务">
            <app-icon name="arrowRight" :size="16" />
          </button>
        </div>
      </div>

      <aside class="agent-pane" :class="{ collapsed: artifactsCollapsed }">
        <template v-if="!artifactsCollapsed">
          <header class="pane-head">
            <span>产出文件</span>
            <div class="pane-actions">
              <button class="pane-link" @click="refreshArtifacts">刷新</button>
              <button class="pane-icon" title="收起产物" @click="artifactsCollapsed = true">›</button>
            </div>
          </header>
          <div class="pane-scroll">
            <div v-if="!agentArtifacts.length" class="agent-empty-side">还没有文件。让 Agent 写 <code>outputs/...</code>。</div>
            <div v-for="f in agentArtifacts" :key="f.path" class="artifact-row" @click="openArtifact(f.path)">
              <app-icon name="fileText" :size="14" />
              <span class="artifact-name">{{ f.name }}</span>
              <span class="muted small">{{ (f.size / 1024).toFixed(1) }} KB</span>
            </div>
          </div>
        </template>
        <button v-else class="pane-rail" title="展开产物" @click="artifactsCollapsed = false">
          <app-icon name="fileText" :size="16" />
          <span>产物</span>
        </button>
      </aside>
    </div>
  </section>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useCaseStore } from '@/stores/useCaseStore'
import MarkdownView from '@/components/MarkdownView.vue'
import { downloadGroupReport, readHomeScenario, scenarioLabel } from '@/api/groupScenario'

const store = useCaseStore()
const {
  agentMessages,
  agentPrompt,
  agentRunning,
  agentStatus,
  agentError,
  agentTaskId,
  agentSessionId,
  agentArtifacts,
  agentSessions,
  agentCurrentKey,
} = storeToRefs(store)
const {
  runAgent,
  cancelAgent,
  newAgentTask,
  refreshArtifacts,
  openArtifact,
  selectAgentSession,
  deleteAgentSession,
  loadAgentSessions,
} = store

const suggestions = [
  '诊断 5 个地块，说明每个地块的主要限制，并给出分地块建议。',
  '按第五组报告比较 A 化学、B 有机、C 排水、D 综合，说明各自的适用条件。',
  '用当前情景生成第五组四路线两年实施与监测计划，给出保存路径和简短摘要。',
]

const homeScenario = ref(readHomeScenario())
const refreshScenario = () => { homeScenario.value = readHomeScenario() }
onMounted(() => {
  window.addEventListener('storage', refreshScenario)
  window.addEventListener('pageshow', refreshScenario)
})
onUnmounted(() => {
  window.removeEventListener('storage', refreshScenario)
  window.removeEventListener('pageshow', refreshScenario)
})
const exporting = ref(false)
const exportStatus = ref('')
async function exportPlan() {
  exporting.value = true
  exportStatus.value = '正在导出方案…'
  try {
    refreshScenario()
    await downloadGroupReport({ snapshot: homeScenario.value })
    exportStatus.value = '两年方案已生成。'
    await refreshArtifacts()
  } catch (err) {
    exportStatus.value = err.message
  } finally {
    exporting.value = false
  }
}

const historyCollapsed = ref(false)
const artifactsCollapsed = ref(false)
const threadRef = ref(null)

const gridStyle = computed(() => ({
  gridTemplateColumns: `${historyCollapsed.value ? '46px' : '240px'} minmax(0, 1fr) ${artifactsCollapsed.value ? '46px' : '260px'}`,
}))

const toolCount = computed(() => agentMessages.value.filter(m => m.kind === 'tool').length)
const statusClass = computed(() => {
  if (agentStatus.value === '完成') return 'tag-green'
  if (agentStatus.value === '失败') return 'tag-red'
  if (agentStatus.value === '运行中' || agentStatus.value === '执行中') return 'tag-amber'
  return 'tag-gray'
})

const formatTime = ts => {
  if (!ts) return '—'
  return new Date(ts).toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

const scrollThread = () => {
  nextTick(() => {
    if (threadRef.value) threadRef.value.scrollTop = threadRef.value.scrollHeight
  })
}

watch(() => agentMessages.value.length, scrollThread, { flush: 'post' })
watch(agentRunning, scrollThread, { flush: 'post' })
watch(() => agentMessages.value.at(-1)?.text, scrollThread, { flush: 'post' })

const submit = () => runAgent(agentPrompt.value)
const runSuggestion = text => runAgent(text)
</script>
