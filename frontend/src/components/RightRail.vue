<template>
  <aside class="right-rail">
    <section class="rail-card rail-current">
      <header>
        <span class="rail-title">当前地块</span>
        <span
          class="cell-tag"
          :class="selectedPlotData.status === 'blocked' ? 'tag-red' : selectedPlotData.status === 'limited' ? 'tag-orange' : selectedPlotData.status === 'watch' ? 'tag-amber' : 'tag-green'"
        >{{ selectedPlotData.statusLabel }}</span>
      </header>
      <div class="current-id">{{ selectedPlotData.id }}</div>
      <div class="current-metrics">
        <div><span>pH</span><b>{{ num(selectedPlotData.ph, 1) }}</b></div>
        <div><span>ECe</span><b>{{ num(selectedPlotData.ece, 1) }}</b></div>
        <div><span>有机质</span><b>{{ num(selectedPlotData.om) }}</b></div>
        <div><span>容重</span><b>{{ num(selectedPlotData.bd, 2) }}</b></div>
      </div>
      <button class="rail-link" @click="openCalc(selectedPlotData.id)">
        <app-icon name="calculator" :size="14" /> 查看计算明细
      </button>
    </section>

    <section class="rail-card rail-gap">
      <header>
        <span class="rail-title"><app-icon name="alert" :size="15" /> 数据缺口</span>
        <span class="count">{{ gaps.length }}</span>
      </header>
      <ul>
        <li v-for="g in gaps" :key="g">{{ g }}</li>
        <li v-if="!gaps.length">暂无缺口记录</li>
      </ul>
      <p class="rail-note">钠化程度需 ESP/SAR/CEC；缺失时石膏只给条件性建议。</p>
      <button class="rail-link" @click="openTestPlan">
        查看补测建议 <app-icon name="arrowRight" :size="13" />
      </button>
    </section>

    <section class="rail-card" :class="{ 'is-updating': scenarioLoading }">
      <header>
        <span class="rail-title">方案比较</span>
        <button class="link" @click="goRouteTab">查看全部</button>
      </header>
      <div v-for="r in routeList" :key="r.id" class="route-mini" @click="goRouteTab">
        <span class="route-mini-id">{{ r.id }}</span>
        <span class="route-mini-name">{{ r.name }}</span>
        <span class="cell-tag" :class="routeClass(r.displaySuitabilityKey)">{{ r.displaySuitability }}</span>
      </div>
      <div v-if="!routeList.length" class="rail-note">暂无路线结果。</div>
    </section>

    <section class="rail-card">
      <header>
        <span class="rail-title">依据追溯</span>
        <button class="link" @click="goSourceTab">全部</button>
      </header>
      <div v-for="s in sources.slice(0, 3)" :key="s.id" class="source-mini" @click="openSource(s.id)">
        <app-icon name="fileText" :size="15" />
        <div>
          <div class="source-mini-title">{{ s.title }}</div>
          <div class="source-mini-meta">{{ s.meta }}</div>
        </div>
      </div>
    </section>
  </aside>
</template>

<script setup>
import { computed } from 'vue'
import { storeToRefs } from 'pinia'
import { useCaseStore } from '@/stores/useCaseStore'

const store = useCaseStore()
const { selectedPlotData, routeList, sources, scenarioLoading, missingFields } = storeToRefs(store)
const { openCalc, openTestPlan, goRouteTab, goSourceTab, openSource, routeClass, num } = store

const gaps = computed(() => (missingFields.value || []).slice(0, 6))
</script>
