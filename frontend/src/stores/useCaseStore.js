import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { ElMessage } from 'element-plus'
import REFERENCE from '@/data/case'
import { fetchAnalysisDefaults, postAnalysis, request } from '@/api/analysis'
import { readHomeScenario } from '@/api/groupScenario'
import { readAgentEvents } from '@/api/agentEvents'

const API_BASE = import.meta.env.VITE_API_BASE || ''

const FEE_FALLBACK = {
  materials: '材料费',
  transport: '运输费',
  processing: '处理/转化',
  application: '施用/施工',
  drainage: '排水改造',
  water: '淋洗水费',
  monitoring: '监测',
  management: '管理及其他',
}

const QC_ACTIONS = {
  '单位与量纲': '统一单位',
  '缺失值': '补录/补测',
  '负值': '检查录入',
  '非有限值': '检查录入',
  '越界': '检查录入',
  '枚举与规范化': '统一分级口径',
  'EC 测定方法': '按 25℃饱和糊状土重测',
  '钠化判定': '补测 ESP/SAR/CEC',
  '排水条件': '现场调查去向与水质',
  '材料品质': '送检',
  '出苗率': '仅作现状',
}

const STATUS_LABEL = { blocked: '阻断', limited: '受限', watch: '关注', normal: '正常' }

const EMPTY_PLOT = {
  id: '—', area_mu: 0, ph: null, ece: null, om: null, bd: null, emergence: null,
  drainage: '—', drainage_key: null, salt_class: '不可评价', saltKey: 'none',
  yield_potential: null, limits: [], preconditions: [], recommendation: '—', route: '—',
  rules: [], status: 'blocked', statusLabel: '—', judgement: '—', missing: [], calculation: null,
}

const clone = value => (value == null ? value : JSON.parse(JSON.stringify(value)))

const num = (value, digits = null) => {
  if (value === null || value === undefined || value === '') return '—'
  const n = Number(value)
  if (!Number.isFinite(n)) return '—'
  return digits === null ? String(n) : n.toFixed(digits)
}

const saltKeyOf = saltClass => {
  if (saltClass === '非盐化' || saltClass === '轻度') return 'light'
  if (saltClass === '中度') return 'moderate'
  if (saltClass === '重度' || saltClass === '盐土') return 'heavy'
  return 'none'
}

export const useCaseStore = defineStore('case', () => {
  // ---------- 分析状态 ----------
  const loading = ref(true)
  const analysisLoading = ref(false)
  const exporting = ref(false)
  const analysis = ref(null)
  const analysisError = ref('')
  const defaults = ref(null)
  const inputs = ref(null)
  const lastAnalysisInputs = ref(null)
  const inputEditorOpen = ref(false)

  // ---------- 视图状态 ----------
  const activeTab = ref('overview')
  const selectedPlot = ref('S04')
  const calcOpen = ref(false)
  const sourceOpen = ref(false)
  const activeSourceId = ref('S-02')
  const testPlanOpen = ref(false)
  const sourceFilter = ref('全部')
  const chatOpen = ref(false)
  const chatLoading = ref(false)
  const chatInput = ref('')

  const chatMessages = ref([
    {
      role: 'assistant',
      text: '我是土壤健康诊断助手。可以问我：S04 为什么只能条件性？四条路线怎么选？两年预算怎么分？',
      thinking: '',
    },
  ])

  const agentMessages = ref([])
  const agentPrompt = ref('')
  const agentRunning = ref(false)
  const agentStatus = ref('待命')
  const agentError = ref('')
  const agentTaskId = ref('')
  const agentSessionId = ref('')
  const agentArtifacts = ref([])
  const agentSessions = ref([])
  const agentCurrentKey = ref('')
  const artifactOpen = ref(false)
  const artifactName = ref('')
  const artifactContent = ref('')

  const tabs = ref([
    { id: 'overview', label: '总览' },
    { id: 'qc', label: '数据与质控' },
    { id: 'limits', label: '限制因素' },
    { id: 'routes', label: '方案比较' },
    { id: 'cost', label: '资源与费用' },
    { id: 'plan', label: '两年计划' },
    { id: 'sources', label: '依据追溯' },
  ])

  const navGroups = computed(() => [
    {
      label: '工作台',
      items: [
        { id: 'agent', label: 'Agent 助手', icon: 'chat' },
      ],
    },
    {
      label: '记录与知识',
      items: [
        { id: 'records', label: '诊断记录', icon: 'history' },
        { id: 'library', label: '资料库', icon: 'book' },
      ],
    },
    {
      label: '系统',
      items: [{ id: 'settings', label: '设置', icon: 'settings' }],
    },
  ])

  const scenarioOptions = ref([
    { value: 'base', label: '基础供水 40 m³/(亩·年)' },
    { value: 'reduced', label: '供水上限 −25% · 30 m³/(亩·年)' },
  ])

  // ---------- 分析派生数据 ----------
  const scenario = computed(() => inputs.value?.scenario || analysis.value?.scenario || 'base')
  const isReduced = computed(() => scenario.value === 'reduced')
  const scenarioLoading = computed(() => analysisLoading.value)
  const reanalyzing = computed(() => analysisLoading.value)
  const kpiWater = computed(() => analysis.value?.water_cap ?? (isReduced.value ? 30 : 40))
  const analysisStatus = computed(() => {
    if (analysisLoading.value) return 'loading'
    if (!analysis.value) return analysisError.value ? 'error' : 'idle'
    return analysis.value.status === 'invalid' ? 'invalid' : 'ok'
  })
  const analysisBlocked = computed(() => analysis.value?.status === 'invalid')
  const constraintIssues = computed(() => analysis.value?.portfolio?.constraint_issues || [])
  const decision = computed(() => analysis.value?.decision || '')
  const water = computed(() => analysis.value?.water || null)

  const plots = computed(() => (analysis.value?.plots || []).map(p => ({
    ...p,
    area: p.area_mu,
    drainageKey: p.drainage_key,
    saltKey: saltKeyOf(p.salt_class),
    rec: p.recommendation,
    recLabel: p.route,
    note: p.route,
    rules: p.triggered_rule_ids || [],
    yieldPotential: p.yield_potential,
    statusLabel: STATUS_LABEL[p.status] || '关注',
  })))

  const selectedPlotData = computed(
    () => plots.value.find(p => p.id === selectedPlot.value) || plots.value[0] || EMPTY_PLOT,
  )

  const limitClass = (t) => {
    if (t.includes('盐')) return 'tag-amber'
    if (t.includes('排水')) return 'tag-orange'
    if (t.includes('结构') || t.includes('压实')) return 'tag-gray'
    if (t.includes('有机质')) return 'tag-blue'
    return 'tag-gray'
  }

  const tableRows = computed(() => [
    { key: 'ph', label: 'pH', unit: '(1:2.5)', clickable: true, value: p => num(p.ph, 1) },
    { key: 'ece', label: 'ECe', unit: '(dS/m)', clickable: true, kind: 'ece' },
    { key: 'om', label: '有机质', unit: '(g/kg)', clickable: true, value: p => num(p.om) },
    { key: 'bd', label: '容重', unit: '(g/cm³)', clickable: true, value: p => num(p.bd, 2) },
    {
      key: 'drainage',
      label: '排水',
      kind: 'tag',
      tags: p => [{
        text: p.drainage || '—',
        cls: p.drainageKey === 'good' ? 'tag-green' : p.drainageKey === 'fair' ? 'tag-amber' : 'tag-orange',
      }],
    },
    { key: 'emergence', label: '出苗率', unit: '(%)', clickable: true, value: p => num(p.emergence) },
    {
      key: 'salt',
      label: '盐分等级',
      kind: 'tag',
      tags: p => [{
        text: p.salt_class,
        cls: p.saltKey === 'light' ? 'tag-green' : p.saltKey === 'moderate' ? 'tag-amber' : p.saltKey === 'none' ? 'tag-gray' : 'tag-orange',
      }],
    },
    {
      key: 'sodicity',
      label: '钠化',
      kind: 'tag',
      tags: p => [{
        text: (p.missing || []).includes('ESP') || (p.missing || []).includes('CEC') ? '待测' : p.judgement,
        cls: 'tag-gray',
      }],
    },
    {
      key: 'limits',
      label: '主要限制',
      kind: 'tag',
      tags: p => (p.limits || []).map(t => ({ text: t, cls: limitClass(t) })),
    },
    {
      key: 'rec',
      label: '建议',
      kind: 'tag',
      tags: p => [{ text: p.rec || '—', cls: p.blocked ? 'tag-red' : p.drainageKey === 'poor' ? 'tag-orange' : 'tag-green' }],
    },
  ])

  const eceOption = computed(() => {
    const selected = selectedPlot.value
    const colorOf = p => (p.saltKey === 'light' ? '#7C9A72' : p.saltKey === 'moderate' ? '#C49A4A' : p.saltKey === 'none' ? '#B9AE99' : '#A65A3A')
    return {
      animationDuration: 420,
      animationDurationUpdate: 320,
      animationEasingUpdate: 'cubicOut',
      grid: { left: 46, right: 42, top: 20, bottom: 26 },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        backgroundColor: '#2B2A26',
        borderWidth: 0,
        textStyle: { color: '#FFFDF8', fontSize: 12 },
        transitionDuration: 0.15,
        extraCssText: 'box-shadow:0 8px 24px rgba(40,35,25,.18);border-radius:4px;',
        formatter: params => {
          const p = params[0]
          const ece = p.value === null || p.value === undefined ? '—' : Number(p.value).toFixed(1)
          return `${p.name}<br/>ECe ${ece} dS/m`
        },
      },
      xAxis: {
        type: 'value',
        min: 0,
        max: 10,
        interval: 2,
        axisLabel: { color: '#8A8272', fontSize: 10 },
        splitLine: { lineStyle: { color: '#EEE7DA' } },
        axisLine: { show: false },
        axisTick: { show: false },
      },
      yAxis: {
        type: 'category',
        inverse: true,
        data: plots.value.map(p => p.id),
        axisTick: { show: false },
        axisLine: { show: false },
        axisLabel: { color: '#5C574C', fontSize: 11 },
      },
      series: [{
        type: 'bar',
        barWidth: 11,
        data: plots.value.map(p => ({
          value: p.ece,
          itemStyle: {
            color: colorOf(p),
            borderRadius: [0, 3, 3, 0],
            borderColor: p.id === selected ? '#2F4A2C' : 'transparent',
            borderWidth: p.id === selected ? 1.5 : 0,
          },
        })),
        label: {
          show: true,
          position: 'right',
          formatter: params => (params.value === null || params.value === undefined ? '—' : Number(params.value).toFixed(1)),
          color: '#5C574C',
          fontSize: 11,
        },
        emphasis: { itemStyle: { shadowBlur: 10, shadowColor: 'rgba(79,107,74,.22)' } },
        markLine: {
          silent: true,
          symbol: 'none',
          lineStyle: { color: '#B9AE99', type: 'dashed', width: 1 },
          label: { show: false },
          data: [{ xAxis: 2 }, { xAxis: 4 }, { xAxis: 8 }],
        },
      }],
    }
  })

  const yieldOption = computed(() => {
    const selected = selectedPlot.value
    return {
      animationDuration: 420,
      animationDurationUpdate: 320,
      animationEasingUpdate: 'cubicOut',
      grid: { left: 44, right: 20, top: 30, bottom: 26 },
      tooltip: {
        trigger: 'axis',
        backgroundColor: '#2B2A26',
        borderWidth: 0,
        textStyle: { color: '#FFFDF8', fontSize: 12 },
        transitionDuration: 0.15,
        extraCssText: 'box-shadow:0 8px 24px rgba(40,35,25,.18);border-radius:4px;',
        formatter: params => {
          const v = params[0].value
          return `${params[0].name}<br/>相对产量潜力 ${v === null || v === undefined ? '不可评价' : `${v}%`}`
        },
      },
      xAxis: {
        type: 'category',
        data: plots.value.map(p => p.id),
        axisTick: { show: false },
        axisLine: { lineStyle: { color: '#DDD4C4' } },
        axisLabel: { color: '#5C574C', fontSize: 11 },
      },
      yAxis: {
        type: 'value',
        min: 0,
        max: 100,
        interval: 20,
        axisLabel: { formatter: '{value}%', color: '#8A8272', fontSize: 10 },
        splitLine: { lineStyle: { color: '#EEE7DA' } },
        axisLine: { show: false },
        axisTick: { show: false },
      },
      series: [{
        type: 'bar',
        barWidth: 20,
        data: plots.value.map(p => ({
          value: p.yieldPotential,
          itemStyle: { color: p.id === selected ? '#3F5A3A' : '#7C9A72', borderRadius: [3, 3, 0, 0] },
        })),
        label: {
          show: true,
          position: 'top',
          formatter: params => (params.value === null || params.value === undefined ? '—' : `${params.value}%`),
          color: '#5C574C',
          fontSize: 11,
        },
        emphasis: { itemStyle: { shadowBlur: 10, shadowColor: 'rgba(79,107,74,.22)' } },
      }],
    }
  })

  const routeList = computed(() => (analysis.value?.routes || []).map(r => {
    const ledger = r.ledger || {}
    const ids = r.plot_ids || []
    const resourceShortage = Object.values(ledger.resources || {}).some(resource => resource.shortage_dry_t > 0)
    const constrained = ledger.within_budget === false || ledger.within_water_cap === false || resourceShortage
    const status = !ids.length ? '无地块进入' : constrained ? '受约束' : '条件待核'
    return {
      ...r,
      plots: ids.length ? ids.join('、') : '无',
      treatedArea: r.treated_area_mu || 0,
      cost: ((ledger.total_cny || 0) / 10000).toFixed(1),
      costNote: `两年 · ${r.treated_area_mu || 0} 亩`,
      displaySuitability: status,
      displaySuitabilityKey: status === '受约束' ? 'mid' : 'conditional',
    }
  }))

  const resourceRows = computed(() => {
    const portfolio = analysis.value?.portfolio
    if (!portfolio) return []
    const rows = [
      { key: 'straw', name: '玉米秸秆（干基）', unit: 't', note: '按 30% 产炭率折算成品；原料不等于成品' },
      { key: 'manure', name: '腐熟粪肥（干基）', unit: 't', note: '按含水率折算湿基；高盐地块减量' },
    ].map(item => {
      const res = portfolio.resources?.[item.key] || {}
      return {
        ...item,
        supply: res.supply_dry_t ?? 0,
        demand: res.demand_dry_t ?? 0,
        shortage: res.shortage_dry_t ?? 0,
      }
    })
    const w = water.value
    if (w) {
      const demand = w.extra_m3_per_mu_year_unrounded ?? w.planned_m3_per_mu_year ?? 0
      const supply = w.cap_m3_per_mu_year ?? 0
      rows.push({
        key: 'water',
        name: '淋洗投水情景',
        unit: 'm³/(亩·年)',
        note: w.status === 'budgeted' ? '按 N/I 与稳态 LR 估算的新增量' : '用学生模拟拟投水比较限额，实施安排见两年计划',
        supply,
        demand,
        shortage: Math.max(0, demand - supply),
      })
    }
    return rows.map(r => ({
      ...r,
      pct: r.supply > 0 ? Math.round(r.demand / r.supply * 100) : 0,
      over: r.shortage > 0,
    }))
  })

  const feeLabels = computed(() => analysis.value?.portfolio?.fee_labels || FEE_FALLBACK)

  const costRows = computed(() => {
    const portfolio = analysis.value?.portfolio
    if (!portfolio) return []
    const total = portfolio.total_cny || 0
    return Object.entries(portfolio.fees_cny || {}).map(([key, cny]) => ({
      key,
      item: feeLabels.value[key] || FEE_FALLBACK[key] || key,
      amount: cny / 10000,
      pct: total > 0 ? Math.round((cny / total) * 100) : 0,
      note: '学生模拟单价',
    }))
  })

  const costTotal = computed(() => (analysis.value?.portfolio?.total_cny || 0) / 10000)
  const budgetWan = computed(() => (analysis.value?.portfolio?.budget_cny || 0) / 10000)
  const budgetPct = computed(() => (budgetWan.value > 0 ? Math.min(100, Math.round((costTotal.value / budgetWan.value) * 100)) : 0))
  const budgetLeft = computed(() => ((analysis.value?.portfolio?.budget_remaining_cny || 0) / 10000).toFixed(1))
  const withinBudget = computed(() => analysis.value?.portfolio?.within_budget !== false)

  const qc = computed(() => (analysis.value?.qc?.checks || []).map(c => ({
    item: c.item,
    result: c.result,
    detail: c.detail,
    level: c.result === '通过' ? 'ok' : c.result === '仅现状' ? 'info' : 'warn',
    action: QC_ACTIONS[c.item] || '核对',
  })))

  const qcErrors = computed(() => analysis.value?.qc?.errors || [])
  const qcStats = computed(() => {
    const check = analysis.value?.qc
    const errors = check?.errors || []
    return {
      plotCount: check?.plot_count ?? plots.value.length,
      passed: check?.passed === true,
      errorCount: errors.length,
      missingCount: (check?.missing_fields || []).length,
      checkedFields: check?.checks?.length || 0,
    }
  })
  const missingFields = computed(() => analysis.value?.qc?.missing_fields || [])

  const subtitle = computed(() => {
    if (!analysis.value) return REFERENCE.meta.subtitle
    const count = plots.value.length
    return `${count} 个地块 · 两年改良方案 · ${isReduced.value ? '供水上限 −25%' : '基础供水'} · 教学模拟数据`
  })

  const sources = computed(() => REFERENCE.sources)
  const currentSource = computed(() => sources.value.find(s => s.id === activeSourceId.value) || sources.value[0])
  const filteredSources = computed(() => {
    if (sourceFilter.value === '全部') return sources.value
    if (sourceFilter.value === '官方') return sources.value.filter(s => s.type.includes('官方'))
    return sources.value.filter(s => s.type === sourceFilter.value)
  })

  const calc = computed(() => {
    const p = selectedPlotData.value
    const c = p.calculation || {}
    const w = c.water || water.value || {}
    return {
      ...p,
      area: p.area_mu,
      areaM2Text: num(c.area_m2, 0),
      depth: c.depth_m ?? 0.2,
      bdText: num(p.bd, 2),
      MText: num(c.mass_t, 0),
      perMuText: num(c.mass_t_per_mu, 1),
      ecw: w.ECw_dS_m ?? null,
      targetEce: w.target_ECe_dS_m ?? null,
      lr: w.LR ?? null,
      lrBasis: w.lr_basis || '',
      planned: w.planned_m3_per_mu_year ?? null,
      cap: w.cap_m3_per_mu_year ?? kpiWater.value,
      extra: w.extra_m3_per_mu_year ?? null,
      needsNetDemand: w.needs_net_demand !== false,
      plannedWithinCap: w.planned_within_cap,
      waterBasis: w.status === 'budgeted' ? '按同口径 N/I 与 LR 估算的新增量' : '学生模拟拟投水（非实测）',
    }
  })

  const routeClass = key => (key === 'high' ? 'tag-green' : key === 'mid' ? 'tag-amber' : 'tag-orange')
  const sourceClass = type => (type.includes('标准') ? 'tag-blue' : type === '论文' ? 'tag-green' : 'tag-amber')

  const toast = (message, type = 'success') => {
    ElMessage({ message, type, duration: 2200, customClass: 'academic-message', showClose: false })
  }

  // ---------- 分析动作 ----------
  const applyResult = (result, sent) => {
    analysis.value = result
    analysisError.value = ''
    if (result && result.status !== 'invalid') {
      lastAnalysisInputs.value = clone(sent)
    }
  }

  const analyze = async ({ notify = false } = {}) => {
    if (!inputs.value) return null
    analysisLoading.value = true
    analysisError.value = ''
    const sent = clone(inputs.value)
    try {
      const result = await postAnalysis(sent)
      applyResult(result, sent)
      if (notify) {
        if (result.status === 'invalid') {
          toast('质控未通过：请按错误清单修正后重新分析', 'warning')
        } else if (result.status === 'conditional') {
          toast('已重新分析：存在待调整约束，请查看资源与费用')
        } else {
          toast('已按当前输入重新分析')
        }
      }
      return result
    } catch (err) {
      analysisError.value = err?.message || '分析请求失败'
      if (notify) toast(analysisError.value, 'error')
      return null
    } finally {
      analysisLoading.value = false
    }
  }

  const init = async () => {
    loading.value = true
    try {
      const data = await fetchAnalysisDefaults()
      defaults.value = data
      inputs.value = clone(data)
      await analyze()
    } catch (err) {
      analysisError.value = `无法读取分析默认值：${err?.message || '未知错误'}`
    } finally {
      loading.value = false
    }
  }

  const switchTab = (id) => {
    activeTab.value = id
  }

  const selectPlot = (id) => {
    selectedPlot.value = id
  }

  const openCalc = (id) => {
    if (id) selectedPlot.value = id
    chatOpen.value = false
    calcOpen.value = true
  }

  const closeCalc = () => {
    calcOpen.value = false
  }

  const openChat = () => {
    calcOpen.value = false
    chatOpen.value = true
  }

  const closeChat = () => {
    chatOpen.value = false
  }

  const changeScenario = async (val) => {
    if (!inputs.value || val === inputs.value.scenario) return
    const previous = inputs.value.scenario
    inputs.value.scenario = val
    const result = await analyze({ notify: true })
    if (!result) inputs.value.scenario = previous
  }

  const reanalyze = () => analyze({ notify: true })

  const openInputEditor = () => {
    inputEditorOpen.value = true
  }

  const closeInputEditor = () => {
    inputEditorOpen.value = false
  }

  const applyInputs = async (next, { notify = true } = {}) => {
    inputs.value = clone(next)
    inputEditorOpen.value = false
    const result = await analyze({ notify })
    return result
  }

  const resetInputs = async () => {
    if (!defaults.value) {
      toast('尚未读取到教师默认值', 'warning')
      return null
    }
    return applyInputs(defaults.value, { notify: false }).then(result => {
      if (result) toast('已恢复教师默认输入并重新分析')
      else toast(analysisError.value || '恢复默认后分析失败', 'error')
      return result
    })
  }

  const inputDraftFrom = () => clone(inputs.value)

  const exportReport = async () => {
    const markdown = analysis.value?.report_markdown
    if (!markdown) {
      toast('当前没有可导出的分析结果，请先完成一次有效分析', 'warning')
      return
    }
    exporting.value = true
    try {
      const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `soil-analysis-${scenario.value}.md`
      a.click()
      URL.revokeObjectURL(url)
    } finally {
      exporting.value = false
    }
  }

  const copyCitation = async () => {
    const s = currentSource.value
    const text = `${s.title}（${s.meta}）`
    try {
      await navigator.clipboard.writeText(text)
      toast('已复制引用')
    } catch (e) {
      toast('复制失败，请手动选择文本', 'warning')
    }
  }

  const goRouteTab = () => {
    activeTab.value = 'routes'
  }

  const goSourceTab = () => {
    activeTab.value = 'sources'
  }

  const openSource = (id) => {
    activeSourceId.value = id
    sourceOpen.value = true
  }

  const openTestPlan = () => {
    testPlanOpen.value = true
  }

  const handleNav = (item) => {
    if (item.id === 'agent') openAgent()
    else switchTab(item.id)
  }

  // ---------- Agent ----------
  const agentPlotOverride = ref('')
  const agentScenario = () => {
    const snapshot = readHomeScenario()
    const selected_plot = agentPlotOverride.value || undefined
    if (snapshot) return { home_scenario: snapshot, selected_plot }
    if (window.location.pathname.endsWith('/agent.html')) return { selected_plot }
    const analysis = lastAnalysisInputs.value
    return analysis ? { analysis } : {}
  }

  const refreshArtifacts = async () => {
    try {
      const res = await fetch(`${API_BASE}/api/agent/artifacts`)
      if (!res.ok) return
      const data = await res.json()
      agentArtifacts.value = data.files || []
    } catch (e) {
      // artifacts are optional
    }
  }

  const loadAgentSessions = async ({ reportError = false } = {}) => {
    try {
      const data = await request('/api/agent/sessions')
      agentSessions.value = data.sessions || []
    } catch (err) {
      if (reportError) throw err
    }
  }

  let pendingHistoryWrite = Promise.resolve()
  const saveAgentSession = async () => {
    const key = agentCurrentKey.value
    if (!key || !agentMessages.value.some(m => m.kind === 'user')) return
    const firstUser = agentMessages.value.find(m => m.kind === 'user')
    const title = (firstUser?.text || '新任务').replace(/\s+/g, ' ').slice(0, 36)
    const messages = agentMessages.value.slice(-300).map(m => {
      if (m.kind === 'thinking') return { ...m, text: String(m.text || '').slice(0, 12000) }
      if (m.kind === 'tool') return { ...m, result: String(m.result || '').slice(0, 4000) }
      return m
    })
    const body = JSON.stringify({
      id: key, title, sessionId: agentSessionId.value || null,
      messages, status: agentStatus.value,
    })
    pendingHistoryWrite = pendingHistoryWrite.then(async () => {
      try {
        await request('/api/agent/sessions', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body,
        })
        await loadAgentSessions()
      } catch (error) {
        if (agentCurrentKey.value === key) agentError.value ||= '会话未保存：' + error.message
      }
    })
    await pendingHistoryWrite
  }

  const selectAgentSession = async (key, { reportError = false } = {}) => {
    try {
      await pendingHistoryWrite
      const row = await request(`/api/agent/sessions/${encodeURIComponent(key)}`)
      if (agentRunning.value) {
        cancelAgent()
        saveAgentSession()
        agentTaskId.value = ''
        agentRunning.value = false
      }
      agentCurrentKey.value = row.id || key
      const messages = row.messages || []
      const lastUser = messages.findLastIndex(message => message.kind === 'user')
      const legacyFinal = row.final?.trim()
      if (legacyFinal) {
        const duplicate = messages.findLastIndex(message =>
          (message.kind === 'text' || message.kind === 'final') && message.text?.trim() === legacyFinal)
        if (duplicate > lastUser) messages[duplicate] = { ...messages[duplicate], kind: 'final' }
        else messages.push({ kind: 'final', text: row.final })
      }
      agentMessages.value = messages
      agentSessionId.value = row.sessionId || ''
      agentStatus.value = row.status || '待命'
      agentError.value = ''
      agentPrompt.value = ''
      activeTab.value = 'agent'
      chatOpen.value = false
      calcOpen.value = false
      refreshArtifacts()
    } catch (e) {
      if (reportError) throw e
      agentError.value = `读取历史会话失败：${e.message}`
    }
  }

  const deleteAgentSession = async (key) => {
    if (agentRunning.value && agentCurrentKey.value === key) return
    if (!window.confirm('确定删除这条会话记录？')) return
    try {
      await pendingHistoryWrite
      await request('/api/agent/sessions/' + encodeURIComponent(key), { method: 'DELETE' })
    } catch (e) {
      agentError.value = e.message
      return
    }
    if (agentCurrentKey.value === key) {
      agentCurrentKey.value = ''
      newAgentTask()
    }
    await loadAgentSessions()
  }

  const openAgent = () => {
    activeTab.value = 'agent'
    chatOpen.value = false
    calcOpen.value = false
    refreshArtifacts()
    loadAgentSessions()
  }

  const newAgentTask = () => {
    if (agentRunning.value) cancelAgent()
    if (agentMessages.value.length) saveAgentSession()
    agentMessages.value = []
    agentError.value = ''
    agentSessionId.value = ''
    agentTaskId.value = ''
    agentRunning.value = false
    agentCurrentKey.value = ''
    agentStatus.value = '待命'
    agentPrompt.value = ''
  }

  const handleAgentEvent = (event, turn) => {
    if (!event || !event.type) return
    if (event.type === 'task') {
      agentTaskId.value = event.taskId || agentTaskId.value
      return
    }
    if (event.type === 'session') {
      agentSessionId.value = event.sessionId || agentSessionId.value
      return
    }
    if (event.type === 'status') {
      if (event.phase === 'step_start') agentStatus.value = '执行中'
      return
    }
    if (event.type === 'live_start') {
      turn.parts = {}
      agentStatus.value = '模型正在处理'
      return
    }
    if (['thinking_delta', 'text_delta', 'thinking', 'text'].includes(event.type) && event.text) {
      const live = event.type.endsWith('_delta')
      const kind = event.type.startsWith('thinking') ? 'thinking' : 'text'
      const index = turn.parts[kind]
      const part = index === undefined ? null : agentMessages.value[index]
      if (part && (live || part.streaming)) {
        part.text = live ? part.text + event.text : event.text
        part.streaming = live
      } else {
        turn.parts[kind] = agentMessages.value.length
        agentMessages.value.push({ kind, text: event.text, streaming: live, turnId: turn.id })
      }
      agentStatus.value = kind === 'thinking' ? '正在接收推理摘要' : '正在生成回复'
      return
    }
    if (event.type === 'tool_call') {
      agentMessages.value.push({
        kind: 'tool',
        turnId: turn.id,
        callId: event.callId,
        tool: event.tool || 'tool',
        input: event.input || {},
        status: 'running',
        result: '',
      })
      agentStatus.value = '正在调用工具'
      return
    }
    if (event.type === 'tool_result') {
      const tool = agentMessages.value.find(m => m.kind === 'tool' && m.turnId === turn.id && m.callId === event.callId)
      if (tool) {
        tool.status = event.status || 'completed'
        tool.result = String(event.result || '').slice(0, 4000)
      }
      return
    }
    if (event.type === 'final') {
      agentSessionId.value = event.sessionId || agentSessionId.value
      const finalText = event.text?.trim()
      if (!finalText) {
        agentError.value ||= 'Agent 未返回最终答案。'
        agentStatus.value = '失败'
        return
      }
      if (!turn.final) {
        const messages = agentMessages.value
        let start = messages.length
        while (start > 0 && messages[start - 1].turnId === turn.id && messages[start - 1].kind === 'text') start -= 1
        const previousText = messages.slice(start).map(message => message.text.trim()).join('\n')
        const answer = { kind: 'final', text: finalText, turnId: turn.id }
        if (previousText === finalText) messages.splice(start, messages.length - start, answer)
        else messages.push(answer)
      }
      turn.final = true
      agentStatus.value = '完成'
      refreshArtifacts()
      return
    }
    if (event.type === 'turn_end' && (event.reason || {}).kind === 'max-tokens') {
      agentError.value = '模型思考超长，未产出最终答案。请缩短问题或重试。'
      agentStatus.value = '失败'
      return
    }
    if (event.type === 'agent_error') {
      agentError.value = event.message || 'Agent 执行失败'
      agentStatus.value = '失败'
    }
    if (event.type === 'cancelled') {
      agentStatus.value = '已停止'
    }
  }

  const runAgent = async (prompt) => {
    const text = String(prompt ?? agentPrompt.value).trim()
    if (!text || agentRunning.value) return
    if (!agentCurrentKey.value) agentCurrentKey.value = `chat-${Date.now()}`
    const taskId = `task-${Date.now()}`
    const turn = { id: taskId, parts: {}, final: false }
    agentTaskId.value = taskId
    agentMessages.value.push({ kind: 'user', text, turnId: taskId })
    agentPrompt.value = ''
    agentError.value = ''
    agentStatus.value = '运行中'
    agentRunning.value = true
    saveAgentSession()
    try {
      const res = await fetch(`${API_BASE}/api/agent/stream`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          message: text,
          ...agentScenario(),
          session_id: agentSessionId.value || undefined,
          task_id: taskId,
        }),
      })
      if (!res.ok) {
        const data = await res.json().catch(() => ({}))
        throw new Error(data.detail || `HTTP ${res.status}`)
      }
      await readAgentEvents(res, event => {
        if (agentTaskId.value === taskId) handleAgentEvent(event, turn)
      })
      if (agentTaskId.value === taskId && !turn.final && !agentError.value && agentStatus.value !== '已停止') {
        agentError.value = 'Agent 未返回最终答案。'
        agentStatus.value = '失败'
      }
    } catch (err) {
      if (agentTaskId.value !== taskId) return
      agentError.value = `Agent 服务不可用：${err.message}`
      agentStatus.value = '失败'
    } finally {
      if (agentTaskId.value === taskId) {
        agentRunning.value = false
        saveAgentSession()
      }
    }
  }

  const cancelAgent = async () => {
    const taskId = agentTaskId.value
    if (!taskId) return
    try {
      const result = await request('/api/agent/' + encodeURIComponent(taskId) + '/cancel', { method: 'POST' })
      if (!result.ok || agentTaskId.value !== taskId) return
    } catch (e) {
      if (agentTaskId.value === taskId) agentError.value = e.message
      return
    }
    agentRunning.value = false
    agentStatus.value = '已停止'
    saveAgentSession()
  }

  const openArtifact = async (path) => {
    try {
      const res = await fetch(`${API_BASE}/api/agent/artifact?path=${encodeURIComponent(path)}`)
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const data = await res.json()
      artifactName.value = data.name || path
      artifactContent.value = data.content || ''
      artifactOpen.value = true
    } catch (err) {
      agentError.value = `读取产物失败：${err.message}`
    }
  }

  const sendChat = async () => {
    const text = chatInput.value.trim()
    if (!text || chatLoading.value) return
    chatMessages.value.push(
      { role: 'user', text },
      { role: 'assistant', text: '', thinking: '', pending: true, progress: '正在连接模型…' },
    )
    const reply = chatMessages.value.at(-1)
    chatInput.value = ''
    chatLoading.value = true
    let finalized = false
    let receivedThinking = false
    let receivedText = false

    try {
      const res = await fetch(API_BASE + '/api/chat/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: text, ...agentScenario() }),
      })
      if (!res.ok) {
        const data = await res.json().catch(() => ({}))
        throw new Error(typeof data.detail === 'string' ? data.detail : '请求失败（' + res.status + '）')
      }
      await readAgentEvents(res, event => {
        switch (event.type) {
          case 'live_start':
            receivedThinking = false
            receivedText = false
            reply.progress = '模型正在思考…'
            break
          case 'thinking_delta':
            if (!receivedThinking && reply.thinking) reply.thinking += '\n\n'
            reply.thinking += event.text
            receivedThinking = true
            break
          case 'thinking':
            if (!receivedThinking) reply.thinking += (reply.thinking ? '\n\n' : '') + event.text
            break
          case 'text_delta':
            if (!receivedText && reply.text) reply.text += '\n\n'
            reply.text += event.text
            reply.progress = '正在生成回答…'
            receivedText = true
            break
          case 'text':
            if (!receivedText) reply.text += (reply.text ? '\n\n' : '') + event.text
            break
          case 'tool_call':
            reply.progress = event.tool?.endsWith('__baidu_search') ? '正在百度搜索…' : '正在调用工具…'
            break
          case 'tool_result':
            reply.progress = '正在整理工具结果…'
            break
          case 'final':
            if (event.text?.trim()) {
              reply.text = event.text
              finalized = true
            }
            break
          case 'agent_error':
            throw new Error(event.message)
        }
      })
      if (!finalized) throw new Error('Agent 未返回完整回答。')
    } catch (err) {
      reply.error = true
      reply.text += (reply.text ? '\n\n' : '') + 'Agent 服务暂时不可用：' + err.message
    } finally {
      reply.pending = false
      chatLoading.value = false
    }
  }

  return {
    agentPlotOverride,
    meta: ref(REFERENCE.meta),
    subtitle,
    plots,
    tabs,
    navGroups,
    scenarioOptions,
    sources,
    monitoring: ref(REFERENCE.monitoring),
    testPlan: ref(REFERENCE.testPlan),
    routeList,
    tableRows,
    eceOption,
    yieldOption,
    resourceRows,
    costRows,
    costTotal,
    budgetWan,
    budgetPct,
    budgetLeft,
    withinBudget,
    filteredSources,
    currentSource,
    selectedPlotData,
    calc,
    qc,
    qcErrors,
    qcStats,
    missingFields,
    analysis,
    analysisError,
    analysisStatus,
    analysisBlocked,
    analysisLoading,
    constraintIssues,
    decision,
    water,
    defaults,
    inputs,
    inputEditorOpen,
    lastAnalysisInputs,
    loading,
    scenarioLoading,
    reanalyzing,
    exporting,
    activeTab,
    selectedPlot,
    scenario,
    calcOpen,
    sourceOpen,
    testPlanOpen,
    sourceFilter,
    chatOpen,
    chatLoading,
    chatInput,
    chatMessages,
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
    artifactOpen,
    artifactName,
    artifactContent,
    isReduced,
    kpiWater,
    init,
    analyze,
    switchTab,
    selectPlot,
    openCalc,
    closeCalc,
    openChat,
    closeChat,
    openAgent,
    newAgentTask,
    runAgent,
    cancelAgent,
    refreshArtifacts,
    openArtifact,
    loadAgentSessions,
    selectAgentSession,
    deleteAgentSession,
    openSource,
    openTestPlan,
    changeScenario,
    reanalyze,
    resetInputs,
    openInputEditor,
    closeInputEditor,
    applyInputs,
    inputDraftFrom,
    exportReport,
    copyCitation,
    goRouteTab,
    goSourceTab,
    handleNav,
    routeClass,
    sourceClass,
    limitClass,
    sendChat,
    num,
  }
})
