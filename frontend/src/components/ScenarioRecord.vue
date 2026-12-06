<template>
  <article class="scenario-record">
    <header class="workspace-page-heading">
      <div>
        <h2>首页分析</h2>
        <p>{{ snapshot.mode === 'strict' ? '严格模式' : '情景模式' }} · {{ scenarioLabel(snapshot) }}</p>
      </div>
      <button class="workspace-button" type="button" :disabled="exporting" @click="exportPlan">导出两年方案</button>
    </header>
    <p v-if="status" class="workspace-hint" role="status">{{ status }}</p>
    <p class="scenario-record-summary">{{ record.answer.summary }}</p>
    <div v-if="record.answer.sections" class="scenario-record-sections">
      <section v-for="(title, key) in sectionNames" :key="key">
        <h3>{{ title }}</h3>
        <ul>
          <li v-for="(item, index) in record.answer.sections[key]" :key="index">{{ item }}</li>
        </ul>
      </section>
    </div>

    <section v-if="snapshot.workflow || snapshot.checkpoints" class="scenario-record-flow">
      <h3>本次运行流程</h3>
      <ol v-if="snapshot.workflow" class="scenario-record-steps">
        <li v-for="step in snapshot.workflow" :key="step.id">
          <strong>{{ stepNames[step.id] }}</strong>
          <span>{{ stepStatuses[step.status] }}</span>
        </li>
      </ol>
      <dl v-if="snapshot.checkpoints" class="scenario-record-checkpoints">
        <div v-for="(checkpoint, key) in snapshot.checkpoints" :key="key">
          <dt><strong>{{ checkpointNames[key] }}</strong> <span>{{ checkpointStatuses[checkpoint.status] }}</span></dt>
          <dd>{{ checkpoint.detail }}</dd>
        </div>
      </dl>
    </section>

    <section v-if="snapshot.monitoring" class="scenario-record-monitoring">
      <h3>监测反馈</h3>
      <p>{{ snapshot.monitoring.plotId }} 的监测 ECe 为 {{ number(snapshot.monitoring.ece, 2) }} dS/m，
        <template v-if="snapshot.monitoring.reached == null">等待确认监测目标。</template>
        <template v-else>目标为 {{ number(snapshot.monitoring.target, 2) }} dS/m。{{ snapshot.monitoring.reached ? '达到监测目标。' : '尚未达到监测目标。' }}</template></p>
    </section>

    <details class="scenario-record-params">
      <summary>查看本次核算参数</summary>
      <dl>
        <template v-for="(value, key) in snapshot.params" :key="key">
          <dt>{{ parameterNames[key] || key }}</dt>
          <dd>{{ key === 'ecMethod' ? (value === 'saturated' ? '25℃ 饱和泥浆浸提' : '未知') : value }}</dd>
        </template>
      </dl>
    </details>

    <h3>水盐核算</h3>
    <div class="scenario-record-table" tabindex="0" aria-label="分地块水盐核算">
      <table>
        <thead><tr>
          <th scope="col">地块</th><th scope="col">亩</th><th scope="col">pH</th>
          <th scope="col">有机质</th><th scope="col">容重</th><th scope="col">排水</th>
          <th scope="col">当前 ECe</th><th scope="col">ECe 目标</th><th scope="col">LR</th>
          <th scope="col">Wm（m³/亩）</th><th scope="col">Wr（m³/亩）</th>
          <th scope="col">W（m³/亩）</th><th scope="col">净排盐（kg/亩·年）</th>
          <th scope="col">两年后 ECe（盐库预测）</th>
        </tr></thead>
        <tbody>
          <tr v-for="plot in snapshot.plots" :key="plot.id">
            <th scope="row">{{ plot.id }}</th><td>{{ number(plot.area, 0) }}</td><td>{{ number(plot.pH) }}</td>
            <td>{{ number(plot.OM) }}</td><td>{{ number(plot.BD, 2) }}</td><td>{{ plot.drain }}</td>
            <td>{{ number(plot.ECe, 2) }}</td><td>{{ number(plot.target, 2) }}</td>
            <td>{{ number(plot.lr, 3) }}</td><td>{{ number(plot.wm) }}</td><td>{{ number(plot.wr) }}</td>
            <td>{{ number(plot.w) }}</td><td>{{ number(plot.net) }}</td><td>{{ number(plot.ece2, 2) }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <h3>四条路线与 Agent 分析</h3>
    <p class="scenario-record-next">水盐设计达标要求同时满足 ECe 目标和完整需水条件。</p>
    <div class="scenario-record-table" tabindex="0" aria-label="四条路线比较">
      <table>
        <thead><tr>
          <th scope="col">路线</th><th scope="col">水盐设计达标</th><th scope="col">ECe 达标（盐库预测）</th>
          <th scope="col">满足完整需水的地块</th><th scope="col">两年用水（万 m³）</th>
          <th scope="col">两年费用（万元）</th><th scope="col">方案说明</th>
        </tr></thead>
        <tbody>
          <tr v-for="scheme in snapshot.schemes" :key="scheme.key">
            <th scope="row">{{ routeNames[scheme.key] }}</th>
            <td>{{ countStatus(scheme.designReached, scheme.total) }}</td>
            <td>{{ scheme.reached == null ? '—' : scheme.reached + '/' + scheme.total }}</td>
            <td>{{ countStatus(scheme.waterSatisfied, scheme.total) }}</td>
            <td>{{ number(scheme.water, 2, 10000) }}</td>
            <td>{{ number(scheme.cost, 1, 10000) }}</td>
            <td class="scenario-route-note">{{ record.answer.routes[scheme.key] }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-if="!record.answer.sections" class="scenario-record-next"><strong>下一步</strong> {{ record.answer.next_steps }}</p>
  </article>
</template>

<script setup>
import { computed, ref } from 'vue'
import { downloadGroupReport, scenarioLabel } from '@/api/groupScenario'

const props = defineProps({ record: { type: Object, required: true } })
const snapshot = computed(() => props.record.snapshot)
const exporting = ref(false)
const status = ref('')
const routeNames = { A: 'A 化学', B: 'B 有机', C: 'C 排水', D: 'D 综合' }
const sectionNames = { basis: '依据', calculation: '计算', limitations: '限制', next_steps: '下一步' }
const stepNames = {
  read: '读取数据', qc: '质控', diagnosis: '诊断', rules: '规则推理',
  candidates: '初选改良路线', calculation: '定量核算', routes: '工程约束与路线比较',
  output: '分地块方案与两年计划', monitoring: '监测反馈与归档',
}
const stepStatuses = { done: '完成', limited: '条件性输出', blocked: '等待修正' }
const checkpointNames = { d1: 'D1 输入质控', d2: 'D2 钠化资料', d3: 'D3 水量、预算与物料' }
const checkpointStatuses = { passed: '通过', limited: '条件不足', blocked: '暂缓' }
const parameterNames = {
  ECw: '灌溉水 ECw（dS/m）', ET: '玉米季 ET（mm）', waterCap: '额外淋洗水上限（m³/亩·年）',
  budget: '两年预算（万元）', ecMethod: 'EC 测定方法', gypsumPrice: '石膏单价（元/t）',
  organicPrice: '有机肥单价（元/t）', straw: '秸秆（t 干物质）', manure: '粪肥（t 干物质）',
  purchased: '外购有机肥（t）', gypsumPure: '石膏纯度', transportRate: '运输单价', laborRate: '施用人工',
  compostYield: '堆肥干基得率',
}
const number = (value, digits = 1, divisor = 1) =>
  Number.isFinite(value) ? (value / divisor).toFixed(digits) : '—'

function countStatus(count, total) {
  if (count === undefined) return '未记录'
  if (count === null) return '无法核算'
  return `${count}/${total ?? snapshot.value.plots.length}`
}

async function exportPlan() {
  exporting.value = true
  status.value = '正在导出方案…'
  try {
    await downloadGroupReport({ record_id: props.record.id })
    status.value = '两年方案已生成。'
  } catch (err) {
    status.value = err.message
  } finally {
    exporting.value = false
  }
}
</script>

<style scoped>
.scenario-record {
  margin-top: 18px;
  padding: clamp(12px, 2.4vw, 20px);
  background: var(--wb-surface);
  border: 1px solid var(--wb-line);
  border-radius: var(--wb-radius);
}
.scenario-record h2, .scenario-record h3 { margin: 0 0 8px; font-family: var(--wb-sans); }
.scenario-record-summary { padding: 12px; background: var(--wb-accent-soft); border-radius: var(--wb-control); }
.scenario-record-sections {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 280px), 1fr));
  gap: 16px;
  margin: 16px 0;
}
.scenario-record-sections ul { padding-inline-start: 20px; margin: 0; }
.scenario-record-sections li + li { margin-top: 6px; }
.scenario-record-flow, .scenario-record-monitoring { margin: 16px 0; }
.scenario-record-steps {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 24px;
  padding-inline-start: 20px;
  margin: 0;
}
.scenario-record-steps span { display: block; color: var(--wb-muted); font-size: 12px; }
.scenario-record-checkpoints {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr));
  gap: 10px;
  margin: 12px 0 0;
}
.scenario-record-checkpoints > div { padding: 10px; background: var(--wb-panel); border-radius: var(--wb-control); }
.scenario-record-checkpoints dt span { color: var(--wb-accent); }
.scenario-record-checkpoints dd { margin: 4px 0 0; line-height: 1.6; }
.scenario-record-monitoring p { margin: 0; }
.scenario-record-params { margin-bottom: 16px; }
.scenario-record-params summary { cursor: pointer; color: var(--wb-accent); }
.scenario-record-params dl { display: grid; grid-template-columns: minmax(90px, auto) 1fr; gap: 6px 15px; }
.scenario-record-params dd { margin: 0; overflow-wrap: anywhere; }
.scenario-record-table { margin-bottom: 16px; overflow-x: auto; border: 1px solid var(--wb-line); border-radius: var(--wb-control); }
.scenario-record-table table { width: 100%; border-collapse: collapse; font-size: 12px; }
.scenario-record-table :is(th, td) { padding: 8px; text-align: left; border-bottom: 1px solid var(--wb-divider); white-space: nowrap; }
.scenario-record-table thead th { background: var(--wb-panel); }
.scenario-record-table .scenario-route-note { min-width: 200px; white-space: normal; line-height: 1.65; }
.scenario-record-next { color: var(--wb-muted); line-height: 1.65; }
</style>
