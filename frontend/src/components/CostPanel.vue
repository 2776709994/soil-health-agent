<template>
  <section class="tab-panel">
    <div class="split-grid">
      <section class="card">
        <header class="card-head">
          <div><h3>资源供需</h3><p>秸秆、粪肥（干基）与额外淋洗水</p></div>
        </header>
        <div class="resource-list">
          <div v-for="r in resourceRows" :key="r.name" class="resource-row">
            <div class="resource-head">
              <span>{{ r.name }}</span>
              <span class="mono">需 {{ num(r.demand, 1) }} / 供 {{ num(r.supply, 1) }} {{ r.unit }}</span>
            </div>
            <div class="bar"><span :style="{ width: Math.min(100, r.pct) + '%' }" :class="{ over: r.over }"></span></div>
            <div class="resource-note">
              {{ r.note }}
              <span v-if="r.over" class="cell-tag tag-red">缺口 {{ num(r.shortage, 1) }}</span>
            </div>
          </div>
          <div v-if="!resourceRows.length" class="resource-note muted">暂无资源结果：请先完成一次有效分析。</div>
        </div>
        <p class="note-text">原料与成品、干基与湿基分列；产率、单价、拟投水均为学生模拟，需按组员查证参数替换。</p>
      </section>

      <section class="card">
        <header class="card-head">
          <div><h3>费用构成</h3><p>两年合计，含运输、处理、施用、排水与监测</p></div>
        </header>
        <table class="data-table compact">
          <thead><tr><th>项目</th><th>金额</th><th>占比</th></tr></thead>
          <tbody>
            <tr v-for="c in costRows" :key="c.key">
              <td>{{ c.item }}<br><span class="muted small">{{ c.note }}</span></td>
              <td class="mono">{{ c.amount.toFixed(2) }} 万元</td>
              <td><div class="bar small"><span :style="{ width: c.pct + '%' }"></span></div></td>
            </tr>
            <tr v-if="!costRows.length">
              <td colspan="3" class="muted">暂无费用结果。</td>
            </tr>
          </tbody>
        </table>
        <div class="budget-card">
          <div class="budget-line"><span>两年总费用</span><strong>{{ costTotal.toFixed(2) }} 万元</strong></div>
          <div class="budget-line"><span>预算</span><strong>{{ num(budgetWan, 1) }} 万元</strong></div>
          <div class="bar"><span :style="{ width: budgetPct + '%' }" :class="{ over: !withinBudget }"></span></div>
          <p>
            {{ withinBudget ? `剩余 ${budgetLeft} 万元` : `超出预算 ${Math.abs(Number(budgetLeft)).toFixed(1)} 万元` }}。
            费用为按模拟单价测算，需替换为组员查证单价。
          </p>
        </div>
      </section>
    </div>
  </section>
</template>

<script setup>
import { storeToRefs } from 'pinia'
import { useCaseStore } from '@/stores/useCaseStore'

const store = useCaseStore()
const {
  resourceRows, costRows, costTotal, budgetWan, budgetPct, budgetLeft, withinBudget,
} = storeToRefs(store)
const { num } = store
</script>
