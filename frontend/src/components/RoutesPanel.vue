<template>
  <section class="tab-panel">
    <div class="recommend-bar">
      <div class="recommend-icon"><app-icon name="target" :size="18" /></div>
      <div>
        <strong>当前推荐组合</strong>
        {{ decision || '尚无有效分析结果。' }}
      </div>
    </div>

    <div v-if="water && !water.planned_within_cap" class="scenario-banner">
      <app-icon name="alert" :size="16" />
      拟投水 {{ num(water.planned_m3_per_mu_year) }} m³/(亩·年) 超过上限 {{ num(water.cap_m3_per_mu_year) }} m³/(亩·年)：
      淋洗类路线只保留条件性建议，需分期、缩面积或改善水源水质。
    </div>

    <section class="card">
      <header class="card-head">
        <div><h3>3 条改良路线比较</h3><p>费用为两年学生模拟；先看适用地块，再比费用与约束</p></div>
      </header>
      <table class="data-table route-table">
        <thead>
          <tr>
            <th>路线</th><th>核心措施</th><th>进入路线的地块</th><th>处理面积</th><th>两年模拟费用（万元）</th><th>状态</th><th>主要限制</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in routeList" :key="r.id">
            <td><span class="route-id">{{ r.id }}</span> {{ r.name }}</td>
            <td>{{ r.measures }}</td>
            <td>{{ r.plots }}</td>
            <td class="mono">{{ r.treatedArea }} 亩</td>
            <td>
              <span class="strong">{{ r.cost }}</span><br>
              <span class="muted small">{{ r.costNote }}</span>
            </td>
            <td><span class="cell-tag" :class="routeClass(r.displaySuitabilityKey)">{{ r.displaySuitability }}</span></td>
            <td class="muted">{{ r.limits }}</td>
          </tr>
          <tr v-if="!routeList.length">
            <td colspan="7" class="muted">暂无路线结果：请先完成一次有效分析。</td>
          </tr>
        </tbody>
      </table>
    </section>

    <div class="note-band">
      <app-icon name="info" :size="16" />
      ESP/SAR/CEC 与排水去向缺失时，C 路线不给精确石膏用量；费用、产率与单价均为学生模拟，需组员查证替换。
    </div>
  </section>
</template>

<script setup>
import { storeToRefs } from 'pinia'
import { useCaseStore } from '@/stores/useCaseStore'

const store = useCaseStore()
const { routeList, decision, water } = storeToRefs(store)
const { routeClass, num } = store
</script>
