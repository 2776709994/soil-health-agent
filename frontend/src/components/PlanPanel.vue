<template>
  <section class="tab-panel">
    <section v-if="annualRows.length" class="card">
      <header class="card-head">
        <div><h3>分地块两年安排</h3><p>{{ analysis.portfolio.water_basis }}</p></div>
      </header>
      <p v-if="constraintIssues.length" class="note-text">需先调整 {{ constraintIssues.join('、') }}。</p>
      <table class="data-table compact">
        <thead><tr><th>年度</th><th>地块</th><th>拟安排</th><th>额外用水（m³）</th><th>模拟费用（元）</th></tr></thead>
        <tbody>
          <tr v-for="row in annualRows" :key="`${row.plot_id}-${row.year}`">
            <td>第 {{ row.year }} 年</td>
            <td class="strong">{{ row.plot_id }}</td>
            <td>{{ workFor(row) }} <span v-if="row.conditional" class="cell-tag tag-amber">条件待核</span></td>
            <td class="mono">{{ row.planned_water_m3.toLocaleString('zh-CN') }}</td>
            <td class="mono">{{ row.total_cny.toLocaleString('zh-CN', { minimumFractionDigits: 2 }) }}</td>
          </tr>
        </tbody>
      </table>
    </section>
    <section v-else class="card">
      <p class="note-text">完成有效分析后显示分地块两年安排。</p>
    </section>

    <section class="card">
      <header class="card-head">
        <div><h3>两年监测计划</h3><p>土壤、排水与作物</p></div>
      </header>
      <table class="data-table">
        <thead><tr><th>指标</th><th>频率</th><th>点位</th><th>目的</th></tr></thead>
        <tbody>
          <tr v-for="m in monitoring" :key="m.indicator">
            <td class="strong">{{ m.indicator }}</td>
            <td>{{ m.frequency }}</td>
            <td>{{ m.points }}</td>
            <td class="muted">{{ m.purpose }}</td>
          </tr>
        </tbody>
      </table>
      <p class="note-text">出苗率用于记录现状。评估措施效果需要对照与重复观测。</p>
    </section>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useCaseStore } from '@/stores/useCaseStore'

const { analysis, monitoring, constraintIssues } = storeToRefs(useCaseStore())
const annualRows = computed(() => [...(analysis.value?.portfolio?.rows || [])].sort((a, b) => a.year - b.year))
const activities = {
  A: ['有机物料改良与监测', '根据复测调整有机物料投入'],
  B: ['生物炭小试与限额淋洗', '复测后调整淋洗与有机物料投入'],
  C: ['调查排水去向，安排改造并补测', '核实排水与钠化后再定后续措施'],
  HOLD: ['补测与基线监测', '按复测结果重定措施'],
}
const workFor = row => activities[row.route]?.[row.year - 1] || '待重新分析'
</script>
