<template>
  <section class="workspace-page" aria-labelledby="records-title">
    <div class="workspace-page-heading">
      <div>
        <h1 id="records-title">诊断记录</h1>
        <p>回看首页用过的参数、核算结果和分析，也可继续已保存的 Agent 会话。</p>
      </div>
      <button type="button" class="workspace-button" :disabled="loading" @click="refresh">
        <app-icon name="refresh" :size="15" /> 刷新
      </button>
    </div>

    <label v-if="allRows.length" class="workspace-search">
      <app-icon name="search" :size="16" />
      <input v-model.trim="query" type="search" aria-label="搜索诊断记录" placeholder="搜索情景参数或会话标题" />
    </label>

    <p v-if="loading" class="workspace-hint" role="status">正在读取记录…</p>
    <p v-if="error" class="workspace-hint is-error" role="alert">{{ error }}</p>
    <p v-if="agentRunning" class="workspace-hint" role="status">Agent 正在执行，任务结束后可以切换会话。</p>

    <ul v-if="rows.length" class="workspace-list">
      <li v-for="row in rows" :key="row.id">
        <button type="button" class="workspace-list-button" :aria-pressed="detail?.id === row.id"
          :disabled="(agentRunning && row.source === 'agent') || Boolean(opening)" @click="open(row)">
          <span class="workspace-file-icon"><app-icon :name="row.source === 'home' ? 'fileText' : 'history'" :size="17" /></span>
          <span class="workspace-list-text">
            <strong>{{ row.title }}</strong>
            <small>{{ formatTime(row.updatedAt) }} · {{ row.source === 'home' ? row.caption : row.messageCount + ' 条消息' }}</small>
          </span>
          <span class="workspace-list-status">{{ opening === row.id ? '正在打开…' : row.status || '已保存' }}</span>
          <app-icon name="chevronRight" :size="16" />
        </button>
      </li>
    </ul>
    <div v-else-if="!error && !loading" class="workspace-blank">
      <app-icon name="history" :size="24" />
      <strong>{{ query ? '没有找到匹配的记录' : '还没有诊断记录' }}</strong>
      <button v-if="!query" type="button" class="workspace-button" @click="store.openAgent()">打开 Agent 助手</button>
    </div>
    <ScenarioRecord v-if="detail" :key="detail.id" :record="detail" />
  </section>
</template>

<script setup>
import { computed, nextTick, onMounted, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useCaseStore } from '@/stores/useCaseStore'
import { listDiagnosisRecords, readDiagnosisRecord, scenarioLabel } from '@/api/groupScenario'
import ScenarioRecord from '@/components/ScenarioRecord.vue'

const store = useCaseStore()
const { agentSessions, agentRunning } = storeToRefs(store)
const query = ref('')
const loading = ref(false)
const opening = ref('')
const error = ref('')
const homeRecords = ref([])
const detail = ref(null)
const allRows = computed(() => [
  ...agentSessions.value.map(row => ({ ...row, source: 'agent' })),
  ...homeRecords.value.map(row => ({
    id: row.id,
    source: 'home',
    title: '首页分析 · ' + scenarioLabel(row),
    caption: row.mode === 'strict' ? '严格模式' : '情景模式',
    updatedAt: row.created_at,
  })),
].sort((a, b) => b.updatedAt - a.updatedAt))
const rows = computed(() => allRows.value.filter(row =>
  row.title.toLowerCase().includes(query.value.toLowerCase()),
))
const formatter = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })

function formatTime(timestamp) {
  return timestamp ? formatter.format(timestamp) : '时间未知'
}

async function refresh() {
  loading.value = true
  error.value = ''
  const [sessions, home] = await Promise.allSettled([
    store.loadAgentSessions({ reportError: true }),
    listDiagnosisRecords(),
  ])
  if (home.status === 'fulfilled') homeRecords.value = home.value.records
  const unavailable = []
  if (sessions.status === 'rejected') unavailable.push('Agent 会话')
  if (home.status === 'rejected') unavailable.push('首页分析')
  if (unavailable.length) error.value = unavailable.join('、') + '暂时无法读取，请刷新重试。'
  loading.value = false
}

async function open(row) {
  opening.value = row.id
  error.value = ''
  try {
    if (row.source === 'home') {
      detail.value = await readDiagnosisRecord(row.id)
      await nextTick()
      document.querySelector('.scenario-record')?.scrollIntoView({ block: 'start' })
    } else {
      await store.selectAgentSession(row.id, { reportError: true })
    }
  } catch (err) {
    error.value = err.message
  } finally {
    opening.value = ''
  }
}

onMounted(refresh)
</script>
