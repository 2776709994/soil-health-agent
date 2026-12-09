<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import WorkspaceHeader from './WorkspaceHeader.vue'
import AppIcon from './AppIcon.vue'
import SoilNumberField from './SoilNumberField.vue'
import { request } from '../api/analysis.js'
import { readAgentEvents } from '../api/agentEvents.js'
import { downloadGroupReport, homeScenarioKey } from '../api/groupScenario.js'
import baselineAnalysis from '../../../engine/group-baseline-analysis.json'

const { createDraft, restoreDraft, compute, scenarioSnapshot, runChecks } = globalThis.SoilGroupCalculator
const storageKey = homeScenarioKey
let stored
try { stored = JSON.parse(sessionStorage.getItem(storageKey))?.draft } catch { /* Storage is optional. */ }
const draft = ref(restoreDraft(stored))
const result = computed(() => compute(draft.value))
const snapshot = computed(() => scenarioSnapshot(draft.value, result.value))
const activeInput = computed(() => draft.value.plots.find(plot => plot.id === draft.value.selected))
const activePlot = computed(() => result.value.plots.find(plot => plot.id === draft.value.selected))
const total = computed(() => result.value.totals)
const quantityFormat = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 })
const strict = computed(() => draft.value.mode === 'strict')
const reportUrl = './agent.html#records'
const format = (value, places = 1) => Number.isFinite(value) ? value.toFixed(places) : '—'
const inWan = (value, places) => Number.isFinite(value) ? format(value / 10000, places) : '—'
const count = (value, denominator = total.value.total) => value == null ? '待核算' : value + '/' + denominator

// 顶部栏是 sticky 的，输入栏固定位置要跟随它的实际高度（窄屏换行时变高）
let topObserver
const syncTopHeight = () => {
  const el = document.querySelector('.soil-top')
  if (!el) return
  const h = Math.round(el.getBoundingClientRect().height)
  if (h > 0) document.documentElement.style.setProperty('--soil-top-h', h + 'px')
}
// 动效：结果面板滚动进入；输入栏吸顶时加深投影
let revealObserver
let stuckFrame = 0
const syncStuck = () => {
  stuckFrame = 0
  const panel = document.querySelector('.soil-inputs')
  if (!panel) return
  const headerH = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--soil-top-h')) || 64
  panel.classList.toggle('is-stuck', panel.getBoundingClientRect().top <= headerH + 11)
}
const onScroll = () => {
  if (stuckFrame) return
  stuckFrame = window.requestAnimationFrame(syncStuck)
}
onMounted(() => {
  syncTopHeight()
  const el = document.querySelector('.soil-top')
  if (el && typeof ResizeObserver === 'function') {
    topObserver = new ResizeObserver(syncTopHeight)
    topObserver.observe(el)
  }
  window.addEventListener('resize', syncTopHeight)

  if ('IntersectionObserver' in window) {
    // 只为视口下方的面板启用进入动效，首屏内容不闪烁
    const targets = Array.from(document.querySelectorAll('.soil-results > .soil-panel'))
      .filter(node => node.getBoundingClientRect().top > window.innerHeight * 0.92)
    targets.forEach((node, index) => {
      node.dataset.reveal = ''
      node.style.setProperty('--reveal-i', String(index % 4))
    })
    revealObserver = new IntersectionObserver(entries => {
      entries.forEach(entry => {
        if (!entry.isIntersecting) return
        entry.target.classList.add('is-in')
        if (revealObserver) revealObserver.unobserve(entry.target)
      })
    }, { rootMargin: '0px 0px -6% 0px', threshold: 0.02 })
    targets.forEach(node => revealObserver.observe(node))
  }

  syncStuck()
  window.addEventListener('scroll', onScroll, { passive: true })
})
onUnmounted(() => {
  if (topObserver) topObserver.disconnect()
  if (revealObserver) revealObserver.disconnect()
  if (stuckFrame) window.cancelAnimationFrame(stuckFrame)
  window.removeEventListener('resize', syncTopHeight)
  window.removeEventListener('scroll', onScroll)
})

window.soilAnalysisSnapshot = () => snapshot.value
watch(snapshot, value => {
  try { sessionStorage.setItem(storageKey, JSON.stringify({ draft: draft.value, snapshot: value })) } catch { /* Storage is optional. */ }
  try { localStorage.setItem(storageKey, JSON.stringify({ snapshot: value })) } catch { /* Storage is optional. */ }
}, { immediate: true, flush: 'sync' })

const coreParams = [
  { key: 'waterCap', label: '额外淋洗上限', unit: 'm³/亩·年' }, { key: 'budget', label: '两年预算', unit: '万元' },
  { key: 'ECw', label: '灌溉水 ECw', unit: 'dS/m' }, { key: 'ET', label: '玉米季 ET', unit: 'mm', simulated: true },
]
const materialParams = [
  { key: 'straw', label: '秸秆', unit: 't 干基' }, { key: 'manure', label: '粪肥', unit: 't 干基' },
  { key: 'purchased', label: '外购有机肥', unit: 't', simulated: true }, { key: 'organicPrice', label: '有机肥单价', unit: '元/t', simulated: true },
  { key: 'gypsumPrice', label: '石膏单价', unit: '元/t', simulated: true }, { key: 'gypsumPure', label: '石膏纯度', unit: '比例', simulated: true },
  { key: 'compostYield', label: '堆肥得率', unit: '比例', simulated: true }, { key: 'transportRate', label: '运输单价', unit: '元/t·km', simulated: true },
  { key: 'laborRate', label: '人工单价', unit: '元/t', simulated: true },
]
const measuredFields = [
  { key: 'area', label: '面积', unit: '亩' }, { key: 'pH', label: 'pH' },
  { key: 'ECe', label: '土壤 ECe', unit: 'dS/m' }, { key: 'OM', label: '有机质', unit: 'g/kg' },
  { key: 'BD', label: '容重', unit: 'g/cm³' }, { key: 'germ', label: '出苗率', unit: '%' },
]
const simulatedFields = [
  { key: 'CEC', label: 'CEC', unit: 'cmol/kg' }, { key: 'ESP', label: 'ESP', unit: '%' }, { key: 'SAR', label: 'SAR' },
  { key: 'target', label: '目标 ECe', unit: 'dS/m' }, { key: 'ECd', label: 'C/D 有效排盐浓度', unit: 'dS/m' },
]
const waterColumns = [
  { key: 'soil', label: '土重', unit: 't/亩' }, { key: 'salt', label: '盐库', unit: 'kg/亩', places: 0 },
  { key: 'lr', label: 'LR', places: 3 }, { key: 'wm', label: '维持需水', unit: 'm³/亩' },
  { key: 'wr', label: '改良需水', unit: 'm³/亩' }, { key: 'waterNeeded', label: '完整需水', unit: 'm³/亩' },
  { key: 'w', label: '拟投水', unit: 'm³/亩' }, { key: 'net', label: '净排盐', unit: 'kg/亩·年' },
  { key: 'ece2', label: '预测 ECe', unit: 'dS/m', places: 2 },
]
const jumps = [
  ['inputs', '输入'], ['overview', '诊断'], ['routes', '候选路线'], ['calculation', '定量核算'],
  ['constraints', '约束比选'], ['plot-plan', '地块建议'], ['monitoring', '监测'],
]
const qualityLabel = computed(() => result.value.halted.partial ? '有输入待修正' : result.value.qc.length ? '通过 · 有待补测项' : '基础输入通过')
const qcIssue = (key, plotId) => result.value.qc.find(item => item.field === key && (item.plotId || undefined) === plotId)
const choosesPlot = id => { draft.value.selected = id }
const ids = computed(() => draft.value.plots.map(plot => plot.id))
const chartScale = computed(() => Math.max(6, ...result.value.plots.flatMap(row => row.qcBlocked ? [] : [row.ECe, row.ece2].filter(Number.isFinite))))
const barWidth = value => (Number.isFinite(value) ? 100 * value / chartScale.value : 0) + '%'

function setPlotField(key, value) {
  activeInput.value[key] = value
  if (key === 'ECe') {
    delete activeInput.value.monitoringEce
    if (draft.value.monitoring?.plotId === activeInput.value.id) draft.value.monitoring = null
  }
}

async function goToIssue(issue) {
  if (issue.plotId) choosesPlot(issue.plotId)
  const field = issue.plotId ? 'plot-' + issue.field : 'param-' + issue.field
  await nextTick()
  const target = document.getElementById(field)
  const details = target?.closest('details')
  if (details) details.open = true
  target?.focus()
}

const baselineDraft = createDraft()
const baselineSnapshot = scenarioSnapshot(baselineDraft, compute(baselineDraft))
const baselineKey = JSON.stringify(baselineSnapshot)
const isBaseline = computed(() => JSON.stringify({
  ...snapshot.value, selectedPlot: baselineSnapshot.selectedPlot,
}) === baselineKey)
const baselineResult = { key: baselineKey, answer: baselineAnalysis, baseline: true }
const latestResult = ref(null)
const modelResult = computed(() => isBaseline.value ? baselineResult : latestResult.value || baselineResult)
const analyzing = ref(false)
const exporting = ref(false)
const message = ref('')
const streamingText = ref('')
const requestKey = computed(() => JSON.stringify(snapshot.value))
const stale = computed(() => modelResult.value.baseline ? !isBaseline.value : modelResult.value.key !== requestKey.value)
const exportLabel = computed(() => result.value.halted.diagnosis ? '导出质控记录'
  : result.value.checkpoints.d3.status === 'passed' ? '导出两年方案' : '导出调整建议')
const sections = { basis: '依据', calculation: '计算', limitations: '限制', next_steps: '下一步' }

const previewLabels = { A: 'A 路线', B: 'B 路线', C: 'C 路线', D: 'D 路线', next_steps: '下一步' }
const previewFields = Object.entries(previewLabels).map(([key, label]) => ({
  label, pattern: new RegExp(String.raw`"${key}"\s*:\s*"((?:[^"\\\x00-\x1f]|\\(?:u[0-9a-fA-F]{4}|["\\/bfnrt]))*)`),
}))
const streamPreview = computed(() => {
  return previewFields.flatMap(({ label, pattern }) => {
    const value = pattern.exec(streamingText.value)?.[1]
    return value ? [{ label, text: JSON.parse('"' + value + '"') }] : []
  })
})

async function analyze() {
  if (analyzing.value || isBaseline.value || result.value.halted.input) return
  analyzing.value = true
  message.value = ''
  streamingText.value = ''
  const key = requestKey.value
  try {
    const response = await request('/api/home-analysis/stream', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: key,
    }, { stream: true })
    let answer
    let analysisError
    await readAgentEvents(response, event => {
      if (event.type === 'text_delta') streamingText.value += event.text
      if (event.type === 'retry') streamingText.value = ''
      if (event.type === 'result') answer = event.answer
      if (event.type === 'error') analysisError = event.message
    })
    if (!answer) throw new Error(analysisError || '模型分析连接已中断，请重试。')
    latestResult.value = { key, answer }
    message.value = answer.record_id ? '分析已保存至诊断记录。' : '当前情景的规则分析已完成。'
  } catch (error) {
    message.value = error.message
  } finally {
    analyzing.value = false
    streamingText.value = ''
  }
}

async function exportReport() {
  if (exporting.value || result.value.halted.input) return
  exporting.value = true
  message.value = ''
  try {
    const recordId = stale.value ? undefined : modelResult.value?.answer.record_id
    await downloadGroupReport({ snapshot: snapshot.value, record_id: recordId })
    message.value = '文件已生成。'
  } catch (error) {
    message.value = error.message
  } finally {
    exporting.value = false
  }
}

function routeStatus(route) {
  const budget = total.value.budget
  if (route.designReached == null || route.cost == null || budget == null || route.organicShortfall == null) return '待核对'
  if (route.designReached !== route.total || route.cost > budget || route.organicShortfall > 0) return '需调整'
  return '条件性通过'
}

const plotAdvice = computed(() => {
  if (activePlot.value.qcBlocked) return '修正输入区异常后重新诊断。'
  if (activePlot.value.waterMeetsNeed === false) return '供水不足，建议调整阶段目标或分期实施，再重算需水。'
  if (activePlot.value.drain === '较差') return '先核实排水去向与水质。排水条件落实后，再评估淋洗与材料施用。'
  if (activePlot.value.fertLevel >= 2) return '结合有机质与容重优先评估培肥或结构改良，施用前核实材料质量。'
  return '维持现有管理，按季复测 ECe 和有机质，依据监测结果调整。'
})

const monitorId = ref(draft.value.selected)
const monitorValue = ref('')
const monitorMessage = ref('')
function addMonitoring() {
  const ece = Number(monitorValue.value)
  const plot = draft.value.plots.find(item => item.id === monitorId.value)
  if (!plot || monitorValue.value === '' || !Number.isFinite(ece) || ece < 0 || ece > 50) return
  if (draft.value.params.ecMethod !== 'saturated') {
    monitorMessage.value = '请先在输入区确认 EC 测定方法。'
    return
  }
  const target = strict.value || !Number.isFinite(plot.target) ? null : plot.target
  plot.ECe = ece
  plot.monitoringEce = true
  draft.value.monitoring = { plotId: plot.id, ece, target, reached: target == null ? null : ece <= target }
  choosesPlot(plot.id)
  monitorValue.value = ''
  monitorMessage.value = '已更新情景并重新质控。'
}

function reset() {
  if (analyzing.value || exporting.value) return
  latestResult.value = null
  message.value = ''
  draft.value = createDraft()
  monitorId.value = draft.value.selected
  monitorValue.value = ''
  monitorMessage.value = ''
}

const printPage = () => window.print()
const checks = ref(runChecks())
const checkCount = computed(() => checks.value.filter(check => check.pass).length)
</script>

<template>
  <div class="soil-dashboard">
    <WorkspaceHeader class="soil-top" />

    <main id="main" class="soil-shell">
      <section class="soil-intro" aria-labelledby="dashboard-title">
        <div>
          <div class="soil-context"><AppIcon name="leaf" :size="16" /> 盐碱化耕地 · 第五组</div>
          <h1 id="dashboard-title">盐碱地诊断与改良</h1>
          <p>核对地块限制，比较改良路线，制定两年监测计划。</p>
        </div>
        <div class="soil-intro-mode">
          <span>运行模式</span>
          <div class="soil-segment" aria-label="运行模式">
            <button type="button" :aria-pressed="!strict" @click="draft.mode = 'scenario'">情景模拟</button>
            <button type="button" :aria-pressed="strict" @click="draft.mode = 'strict'">严格诊断</button>
          </div>
          <small>{{ strict ? '使用已确认数据' : '含学生模拟参数' }}</small>
        </div>
      </section>

      <nav class="soil-jumps" aria-label="工作台章节"><a v-for="[id, label] in jumps" :key="id" :href="'#' + id">{{ label }}</a></nav>

      <div class="soil-layout">
        <aside id="inputs" class="soil-panel soil-inputs" aria-labelledby="input-heading">
          <div class="soil-panel-head"><h2 id="input-heading">输入与质控</h2><button class="soil-quiet" type="button" :disabled="analyzing || exporting" @click="reset"><AppIcon name="refresh" :size="15" />恢复基准</button></div>
          <div class="soil-panel-body">
            <div class="soil-quality" :class="{ 'quality-issue': result.halted.partial }">
              <p role="status"><AppIcon :name="result.halted.partial ? 'alert' : 'check'" :size="17" />{{ qualityLabel }}</p>
              <ul v-if="result.qc.length">
                <li v-for="(issue, index) in result.qc" :key="index">
                  <button v-if="issue.field" type="button" @click="goToIssue(issue)">{{ issue.text }}</button>
                  <span v-else>{{ issue.text }}</span>
                </li>
              </ul>
            </div>

            <h3>全场参数</h3>
            <div class="soil-presets" aria-label="额外供水情景">
              <button type="button" :aria-pressed="draft.params.waterCap === 40" @click="draft.params.waterCap = 40">基准 40</button>
              <button type="button" :aria-pressed="draft.params.waterCap === 30" @click="draft.params.waterCap = 30">减水 30</button>
            </div>
            <div class="soil-field-grid">
              <SoilNumberField v-for="field in coreParams" :key="field.key" :id="'param-' + field.key" :label="field.label"
                :unit="field.unit" v-model="draft.params[field.key]" :issue="qcIssue(field.key)" :disabled="strict && field.simulated" />
              <label class="soil-field soil-full"><span>EC 测定方法</span>
                <select id="param-ecMethod" v-model="draft.params.ecMethod" :aria-invalid="draft.params.ecMethod === 'unknown'">
                  <option value="saturated">25 ℃ 饱和糊状土浸提液</option><option value="unknown">方法不明</option>
                </select>
              </label>
            </div>
            <details class="soil-details">
              <summary>物料及单价</summary>
              <div class="soil-field-grid">
                <SoilNumberField v-for="field in materialParams" :key="field.key" :id="'param-' + field.key" :label="field.label"
                  :unit="field.unit" v-model="draft.params[field.key]" :issue="qcIssue(field.key)" :disabled="strict && field.simulated" />
              </div>
            </details>
            <div class="soil-field-section">
              <h3>地块参数</h3>
              <div class="soil-plot-buttons" aria-label="选择待编辑地块">
                <button v-for="id in ids" :key="id" type="button" :aria-pressed="id === draft.selected" @click="choosesPlot(id)">{{ id }}</button>
              </div>
              <div class="soil-field-grid">
                <SoilNumberField v-for="field in measuredFields" :key="field.key" :id="'plot-' + field.key" :label="field.label"
                  :unit="field.unit" :model-value="activeInput[field.key]" :issue="qcIssue(field.key, activeInput.id)"
                  @update:model-value="setPlotField(field.key, $event)" />
                <label class="soil-field soil-full"><span>排水等级</span><select id="plot-drain" v-model="activeInput.drain">
                  <option>较好</option><option>一般</option><option>较差</option>
                </select></label>
              </div>
              <details v-if="!strict" class="soil-details">
                <summary>学生模拟参数</summary>
                <div class="soil-field-grid">
                  <SoilNumberField v-for="field in simulatedFields" :key="field.key" :id="'plot-' + field.key" :label="field.label"
                    :unit="field.unit" v-model="activeInput[field.key]" :issue="qcIssue(field.key, activeInput.id)" />
                </div>
              </details>
              <p class="soil-help">编辑的是当前情景。教师给定基准可随时恢复。</p>
            </div>
          </div>
        </aside>

        <div class="soil-results">
          <section id="overview" class="soil-panel" aria-labelledby="overview-heading">
            <div class="soil-panel-head"><h2 id="overview-heading"><AppIcon name="map" :size="19" />地块诊断概览</h2><span>{{ ids.length }} 块地</span></div>
            <div class="soil-panel-body soil-overview">
              <div class="soil-table-wrap">
                <table class="soil-table overview-table">
                  <thead><tr><th scope="col">地块</th><th scope="col">主要限制</th><th scope="col">排水</th><th scope="col">证据</th></tr></thead>
                  <tbody><tr v-for="row in result.plots" :key="row.id">
                    <th scope="row">{{ row.id }}</th>
                    <td><span :class="{ 'soil-alert-text': row.qcBlocked }">{{ row.main.join('、') }}</span></td>
                    <td>{{ row.drain }}</td><td>{{ row.evidence }}</td>
                  </tr></tbody>
                </table>
              </div>
              <div class="soil-chart" aria-label="各地块当前和两年后预测 ECe">
                <div class="soil-chart-title">ECe 对照 <small>dS/m</small></div>
                <div v-for="row in result.plots" :key="row.id" class="soil-chart-row">
                  <span>{{ row.id }}</span>
                  <div class="soil-bar-track" :title="'当前 ' + format(row.qcBlocked ? null : row.ECe) + '，预测 ' + format(row.ece2, 2)">
                    <i class="soil-bar-baseline" :style="{ width: barWidth(row.qcBlocked ? null : row.ECe) }"></i>
                    <i class="soil-bar-forecast" :style="{ width: barWidth(row.ece2) }"></i>
                  </div>
                  <b>{{ format(row.ece2, 2) }}</b>
                </div>
                <p class="soil-chart-key"><span>当前</span><span>两年预测</span></p>
              </div>
            </div>
          </section>

          <section id="routes" class="soil-panel" aria-labelledby="route-heading">
            <div class="soil-panel-head"><h2 id="route-heading"><AppIcon name="layers" :size="19" />初选改良路线</h2></div>
            <div class="soil-panel-body">
              <p v-if="result.halted.diagnosis" class="soil-help">修正输入异常后可初选路线。</p>
              <ul v-else class="soil-candidates">
                <li v-for="route in result.candidates" :key="route.key"><span class="soil-route-code">{{ route.key }}</span>
                  <div><strong>{{ route.name.slice(2) }}</strong><p>{{ route.reason }}</p></div>
                </li>
              </ul>
            </div>
          </section>

          <section id="calculation" class="soil-panel" aria-labelledby="calculation-heading">
            <div class="soil-panel-head"><h2 id="calculation-heading"><AppIcon name="calculator" :size="19" />定量核算</h2><span>{{ strict ? '严格诊断' : '情景模拟' }}</span></div>
            <div class="soil-panel-body">
              <h3>水盐核算 · D 综合</h3>
              <div class="soil-table-wrap" tabindex="0" role="region" aria-label="逐地块水盐核算，可横向滚动">
                <table class="soil-table water-table">
                  <thead><tr><th scope="col">地块</th><th v-for="column in waterColumns" :key="column.key" scope="col">{{ column.label }}<small v-if="column.unit">{{ column.unit }}</small></th><th scope="col">水盐设计</th></tr></thead>
                  <tbody><tr v-for="row in result.plots" :key="row.id">
                    <th scope="row">{{ row.id }}</th><td v-for="column in waterColumns" :key="column.key">{{ format(row[column.key], column.places ?? 1) }}</td>
                    <td :class="{ 'soil-alert-text': row.designReached === false }">{{ row.designReached == null ? '待核算' : row.designReached ? '达标' : '需调整' }}</td>
                  </tr></tbody>
                </table>
              </div>
              <p v-if="result.halted.water || total.water == null" class="soil-help">无法核算的项目以「—」显示。输入质控、地块缺测和运行模式会影响是否可算。</p>
              <p v-else class="soil-help">拟投水 = min(供水上限, max(维持需水, 改良需水))。设计达标还需同时满足完整供水与 ECe 目标。</p>
              <details class="soil-details">
                <summary>材料与费用明细 · D 综合</summary>
                <p class="soil-help">暗管和覆盖按排水较差地块面积估算，深松暂沿用报告的 120 亩工程量，监测按每地块两年共 6 样次计。</p>
                <p class="soil-help">石膏产品 {{ format(total.gypsumProduct) }} t · 堆肥 {{ format(total.compost) }} t（干基） · 有机质增量 {{ format(total.omIncrease, 2) }} g/kg（模拟）</p>
                <p v-if="result.halted.cost" class="soil-help">投入或单价不完整，费用合计待核对。</p>
                <div v-else class="soil-table-wrap"><table class="soil-table">
                  <thead><tr><th scope="col">费用项</th><th scope="col">数量</th><th scope="col">金额（元）</th></tr></thead>
                  <tbody><tr v-for="line in total.costLines" :key="line.name"><th scope="row">{{ line.name }}</th><td>{{ quantityFormat.format(line.quantity) }} {{ line.unit }}</td><td>{{ format(line.amount, 0) }}</td></tr>
                    <tr><th scope="row">预备费（小计的 10%）</th><td>—</td><td>{{ format(total.reserve, 0) }}</td></tr><tr><th scope="row">总计</th><td>—</td><td>{{ format(total.costTotal, 0) }}</td></tr>
                  </tbody>
                </table></div>
              </details>
            </div>
          </section>

          <section id="constraints" class="soil-panel" aria-labelledby="constraints-heading">
            <div class="soil-panel-head"><h2 id="constraints-heading"><AppIcon name="scale" :size="19" />工程约束与路线比选</h2></div>
            <div class="soil-panel-body">
              <div class="soil-kpis">
                <div><span>水盐设计达标</span><strong :key="total.designReached">{{ count(total.designReached) }}</strong><small>ECe 预测 {{ count(total.reached) }} · 完整供水 {{ count(total.waterSatisfied) }}</small></div>
                <div><span>两年额外用水</span><strong :key="total.water">{{ inWan(total.water, 2) }} <small>万 m³</small></strong><small>D 综合</small></div>
                <div><span>两年费用</span><strong :key="total.costTotal">{{ inWan(total.costTotal, 1) }} <small>万元</small></strong><small>预算 {{ format(draft.params.budget, 0) }} 万元</small></div>
              </div>
              <p class="soil-constraint-note">{{ result.checkpoints.d3.detail }}</p>
              <div class="soil-table-wrap" tabindex="0" role="region" aria-label="四条路线对比，可横向滚动">
                <table class="soil-table comparison-table">
                  <thead><tr><th scope="col">路线</th><th scope="col">设计达标</th><th scope="col">全场两年用水（万 m³）</th><th scope="col">费用（万元）</th><th scope="col">约束核对</th></tr></thead>
                  <tbody><tr v-for="route in result.schemes" :key="route.key">
                    <th scope="row">{{ route.name }}</th><td>{{ count(route.designReached, route.total) }}</td>
                    <td>{{ inWan(route.water, 2) }}</td><td>{{ inWan(route.cost, 1) }}</td>
                    <td><span class="soil-state" :class="{ 'state-pass': routeStatus(route) === '条件性通过' }">{{ routeStatus(route) }}</span></td>
                  </tr></tbody>
                </table>
              </div>
              <div class="soil-actions" :class="{ 'is-busy': analyzing }">
                <button type="button" class="soil-primary" :disabled="analyzing || isBaseline || result.halted.input" @click="analyze"><AppIcon name="chat" :size="16" />{{ analyzing ? '分析中…' : '重新分析' }}</button>
                <button type="button" class="soil-secondary" :disabled="exporting || result.halted.input" @click="exportReport"><AppIcon name="download" :size="16" />{{ exporting ? '导出中…' : exportLabel }}</button>
                <a :href="reportUrl">诊断记录</a>
              </div>
              <p v-if="message || stale || analyzing || isBaseline" class="soil-help" :class="{ 'is-busy': analyzing }" role="status">{{ analyzing ? 'Agent 正在分析提交时的条件。' : message || (isBaseline ? '修改参数后可重新分析。' : '') }} {{ stale ? (modelResult.baseline ? '条件已变化，下方仍为基准分析。' : '条件已变化，下方为上一组条件的分析。') : '' }}</p>
              <section v-if="analyzing && streamPreview.length" class="soil-agent-answer" aria-labelledby="stream-heading">
                <h3 id="stream-heading">Agent 正在生成</h3>
                <dl><template v-for="item in streamPreview" :key="item.label"><dt>{{ item.label }}</dt><dd>{{ item.text }}</dd></template></dl>
              </section>
              <section class="soil-agent-answer" aria-labelledby="answer-heading">
                <h3 id="answer-heading">{{ modelResult.baseline ? '基准分析' : modelResult.answer.provenance ? 'Agent 分析' : '规则分析' }}</h3><p>{{ modelResult.answer.summary }}</p>
                <div v-if="modelResult.answer.sections" class="soil-answer-grid">
                  <section v-for="(title, key) in sections" :key="key"><h4>{{ title }}</h4><ul><li v-for="line in modelResult.answer.sections[key]" :key="line">{{ line }}</li></ul></section>
                </div>
                <dl v-if="modelResult.answer.routes"><template v-for="(line, key) in modelResult.answer.routes" :key="key"><dt>{{ key }} 路线</dt><dd>{{ line }}</dd></template></dl>
                <p>{{ modelResult.answer.next_steps }}</p>
              </section>
            </div>
          </section>

          <section id="plot-plan" class="soil-panel" aria-labelledby="plan-heading">
            <div class="soil-panel-head"><h2 id="plan-heading"><AppIcon name="clipboard" :size="19" />分地块建议</h2></div>
            <div class="soil-panel-body">
              <div class="soil-plot-buttons soil-plan-buttons" aria-label="选择查看建议的地块">
                <button v-for="id in ids" :key="id" type="button" :aria-pressed="id === draft.selected" aria-controls="selected-plan"
                  @click="choosesPlot(id)">{{ id }}</button>
              </div>
              <div id="selected-plan" class="soil-plan-detail" aria-live="polite">
                <Transition name="soil-swap" mode="out-in">
                  <div :key="activePlot.id">
                    <h3>{{ activePlot.id }} <span>{{ activePlot.main.join('、') }}</span></h3>
                    <p>{{ plotAdvice }}</p>
                    <dl v-if="!activePlot.qcBlocked">
                      <div><dt>当前 ECe</dt><dd>{{ result.halted.salinity ? '待确认' : format(activePlot.ECe, 2) }}</dd></div>
                      <div><dt>两年预估</dt><dd>{{ format(activePlot.ece2, 2) }}</dd></div>
                      <div><dt>完整需水</dt><dd>{{ format(activePlot.waterNeeded, 1) }} m³/亩·年</dd></div>
                      <div><dt>石膏产品</dt><dd>{{ activePlot.gypsumRange ? format(activePlot.gypsumRange[0], 1) + '–' + format(activePlot.gypsumRange[1], 1) : format(activePlot.gypsumProduct, 1) }} t</dd></div>
                    </dl>
                    <p v-if="activePlot.gypsumRange" class="soil-help">区间为模拟估算，假设 CEC 12–18、ESP 10–45%、产品纯度 85%。</p>
                    <p v-if="activePlot.missing.length" class="soil-help">补测与核实：{{ activePlot.missing.join('、') }}。</p>
                  </div>
                </Transition>
              </div>
            </div>
          </section>

          <section id="monitoring" class="soil-panel" aria-labelledby="monitor-heading">
            <div class="soil-panel-head"><h2 id="monitor-heading"><AppIcon name="calendar" :size="19" />两年监测与重算</h2></div>
            <div class="soil-panel-body">
              <p class="soil-help">第一年建立基线，记录土壤、灌溉和排水条件。第二年用监测值复核 ECe 目标和完整供水。</p>
              <form class="soil-monitor" @submit.prevent="addMonitoring">
                <label class="soil-field"><span>监测地块</span><select v-model="monitorId"><option v-for="id in ids" :key="id">{{ id }}</option></select></label>
                <label class="soil-field"><span>实测 ECe（dS/m）</span><input type="number" v-model="monitorValue" step="any" min="0" max="50" required></label>
                <button class="soil-secondary" type="submit">录入并重算</button>
              </form>
              <p class="soil-help" role="status">
                {{ monitorMessage }}
                <span v-if="draft.monitoring">{{ draft.monitoring.plotId }} 实测 {{ format(draft.monitoring.ece, 2) }} dS/m。{{ draft.monitoring.reached == null ? '等待确认监测目标。' : draft.monitoring.reached ? '已达到监测目标。' : '未达到监测目标。' }}</span>
              </p>
              <details class="soil-details">
                <summary>内置测试与复算 · {{ checkCount }}/{{ checks.length }} 通过</summary>
                <ul class="soil-checks"><li v-for="check in checks" :key="check.id"><strong>{{ check.id }} {{ check.name }}</strong> {{ check.pass ? '通过' : '需检查' }}<p>预期：{{ check.expect }}。实际：{{ check.actual }}。</p></li></ul>
                <button class="soil-secondary" type="button" @click="checks = runChecks()">运行内置测试</button>
              </details>
            </div>
          </section>
        </div>
      </div>
      <footer class="soil-footer"><span>课程教学情景 · 第五组</span><button type="button" class="soil-quiet" @click="printPage">打印 / 存 PDF</button></footer>
    </main>
  </div>
</template>
