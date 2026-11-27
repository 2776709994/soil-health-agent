<template>
  <aside class="sidebar">
    <nav class="nav" aria-label="Agent 工作台导航">
      <div v-for="group in navGroups" :key="group.label" class="nav-group">
        <div class="nav-group-label">{{ group.label }}</div>
        <button
          v-for="item in group.items"
          :key="item.id"
          class="nav-item"
          :class="{ active: item.id === activeTab }"
          :aria-current="item.id === activeTab ? 'page' : undefined"
          :aria-label="item.label"
          :title="item.label"
          @click="handleNav(item)"
        >
          <app-icon :name="item.icon" :size="17" />
          <span class="nav-label">{{ item.label }}</span>
          <span v-if="item.count" class="nav-count">{{ item.count }}</span>
        </button>
      </div>
    </nav>

    <div class="plot-section">
      <div class="plot-section-head">
        <span>地块</span>
        <span class="muted">{{ plots.length }}</span>
      </div>
      <button
        v-for="p in plots"
        :key="p.id"
        class="plot-item"
        :class="{ selected: p.id === selectedPlot }"
        @click="selectPlot(p.id)"
      >
        <span class="plot-dot" :class="'dot-' + p.status"></span>
        <span class="plot-main">
          <span class="plot-id">{{ p.id }}</span>
          <span class="plot-meta">{{ p.area }} 亩 · ECe {{ num(p.ece, 1) }} dS/m</span>
          <span class="plot-sub">
            <span>{{ p.statusLabel }}</span>
            <span v-if="p.drainageKey === 'poor'" class="mini-badge">排水受限</span>
          </span>
        </span>
      </button>
      <a class="link-btn" href="./#h-diag">
        查看全部地块 <app-icon name="arrowRight" :size="13" />
      </a>
    </div>

    <div class="sidebar-foot">
      <span class="foot-dot"></span> 教学模拟数据 · 不替代实测
    </div>
  </aside>
</template>

<script setup>
import { storeToRefs } from 'pinia'
import { useCaseStore } from '@/stores/useCaseStore'

const store = useCaseStore()
const { navGroups, plots, selectedPlot, activeTab } = storeToRefs(store)
const { handleNav, selectPlot, num } = store
</script>
