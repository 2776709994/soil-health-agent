<template>
  <section class="kpi-grid">
    <article class="kpi-card">
      <div class="kpi-icon"><app-icon name="map" :size="19" /></div>
      <div class="kpi-body">
        <div class="kpi-value"><count-number :value="totalArea" /><span>亩</span></div>
        <div class="kpi-label">总地块面积</div>
      </div>
    </article>
    <article class="kpi-card">
      <div class="kpi-icon"><app-icon name="dashboard" :size="19" /></div>
      <div class="kpi-body">
        <div class="kpi-value"><count-number :value="plotCount" /><span>个地块</span></div>
        <div class="kpi-label">参与诊断地块</div>
      </div>
    </article>
    <article class="kpi-card">
      <div class="kpi-icon"><app-icon name="wallet" :size="19" /></div>
      <div class="kpi-body">
        <div class="kpi-value"><count-number :value="budgetValue" /><span>万元</span></div>
        <div class="kpi-label">两年改良预算</div>
      </div>
    </article>
    <article class="kpi-card" :class="{ warn: isReduced, 'is-updating': scenarioLoading }">
      <div class="kpi-icon"><app-icon name="droplet" :size="19" /></div>
      <div class="kpi-body">
        <div class="kpi-value"><count-number :value="waterCap" /><span>m³/亩·年</span></div>
        <div class="kpi-label">{{ isReduced ? '供水上限 −25%' : '基础供水标准' }}</div>
      </div>
    </article>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useCaseStore } from '@/stores/useCaseStore'

const store = useCaseStore()
const { plots, budgetWan, kpiWater, isReduced, scenarioLoading } = storeToRefs(store)

const plotCount = computed(() => plots.value.length)
const totalArea = computed(() => Math.round(plots.value.reduce((sum, p) => sum + (Number(p.area_mu) || 0), 0)))
const budgetValue = computed(() => Math.round(Number(budgetWan.value) || 0))
const waterCap = computed(() => Number(kpiWater.value) || 0)
</script>
