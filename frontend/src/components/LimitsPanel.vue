<template>
  <section class="tab-panel">
    <div class="limit-grid">
      <article
        v-for="p in plots"
        :key="p.id"
        class="limit-card"
        :class="{ selected: p.id === selectedPlot }"
        @click="selectPlot(p.id)"
      >
        <header>
          <div class="limit-id">{{ p.id }}</div>
          <span
            class="cell-tag"
            :class="p.status === 'blocked' ? 'tag-red' : p.status === 'limited' ? 'tag-orange' : p.status === 'watch' ? 'tag-amber' : 'tag-green'"
          >{{ p.statusLabel }}</span>
        </header>
        <div class="limit-tags">
          <span v-for="t in p.limits" :key="t" class="cell-tag" :class="limitClass(t)">{{ t }}</span>
          <span v-if="!p.limits.length" class="cell-tag tag-gray">无触发限制项</span>
        </div>
        <p class="limit-note">{{ p.route }}</p>
        <div class="limit-rules">规则：{{ p.rules.join(' · ') || '—' }}</div>
        <div v-if="p.preconditions && p.preconditions.length" class="limit-pre">
          <div v-for="(pre, i) in p.preconditions" :key="i" class="pre-line">· {{ pre }}</div>
        </div>
        <div class="limit-foot">
          <span>ECe {{ num(p.ece, 1) }}</span>
          <span>pH {{ num(p.ph, 1) }}</span>
          <span>出苗 {{ num(p.emergence) }}%</span>
        </div>
      </article>
    </div>
    <div v-if="!plots.length" class="note-band">
      <app-icon name="info" :size="16" />
      当前没有可展示的分地块结果：请先修正质控问题并重新分析。
    </div>
    <div v-else class="note-band">
      <app-icon name="info" :size="16" />
      钠化判定需要 ESP/SAR/CEC；缺失时只给条件性建议，不能仅凭 pH 或 ECe 判定。排水去向与水质未确认前，淋洗类措施保留实施前置条件。
    </div>
  </section>
</template>

<script setup>
import { storeToRefs } from 'pinia'
import { useCaseStore } from '@/stores/useCaseStore'

const store = useCaseStore()
const { plots, selectedPlot } = storeToRefs(store)
const { selectPlot, limitClass, num } = store
</script>
