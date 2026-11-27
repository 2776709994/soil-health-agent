<template>
  <aside class="calc-drawer" :class="{ open: calcOpen }" aria-label="计算明细">
    <header class="drawer-head">
      <div>
        <span class="eyebrow">CALCULATION</span>
        <h2>计算明细</h2>
      </div>
      <button class="icon-btn" @click="closeCalc" aria-label="关闭计算明细"><app-icon name="x" :size="17" /></button>
    </header>

    <div class="plot-pills">
      <button v-for="p in plots" :key="p.id" :class="{ active: p.id === selectedPlot }" @click="selectPlot(p.id)">{{ p.id }}</button>
    </div>

    <div class="drawer-scroll">
      <section class="calc-block">
        <h3>干土质量</h3>
        <div class="formula">M = A × d × ρ</div>
        <div class="calc-table">
          <div><span>A</span><b>{{ calc.area }} 亩 = {{ calc.areaM2Text }} m²</b></div>
          <div><span>d</span><b>{{ num(calc.depth, 2) }} m</b></div>
          <div><span>ρ</span><b>{{ calc.bdText }} t/m³</b></div>
        </div>
        <div class="calc-result"><span>M</span><strong>{{ calc.MText }} t</strong></div>
        <p class="calc-note">折合 {{ calc.perMuText }} t/亩（干基）。</p>
        <p v-if="!calc.calculation" class="calc-warn">该地块没有计算明细：请先完成一次有效分析。</p>
      </section>

      <section class="calc-block">
        <h3>淋洗比例（稳态估算）</h3>
        <div class="formula small">LR = ECw / (5 × ECe,t − ECw)</div>
        <div class="calc-table">
          <div><span>ECw</span><b>{{ num(calc.ecw, 2) }} dS/m</b></div>
          <div><span>ECe,t</span><b>{{ num(calc.targetEce, 1) }} dS/m</b></div>
          <div><span>LR</span><b>{{ calc.lr === null ? '—' : (calc.lr * 100).toFixed(2) + '%' }}</b></div>
        </div>
        <p class="calc-note">
          LR 是<span class="strong">灌溉水淋洗比例</span>：淋洗水占施入灌溉水的份额，无量纲，不能乘根层厚度当作亩均水量。
        </p>
        <div class="calc-table">
          <div><span>拟投水</span><b>{{ num(calc.planned, 1) }} m³/(亩·年)</b></div>
          <div><span>上限</span><b>{{ num(calc.cap, 1) }} m³/(亩·年)</b></div>
        </div>
        <div class="calc-result">
          <span>拟投水</span>
          <strong :class="{ 'over-text': calc.plannedWithinCap === false }">
            {{ calc.plannedWithinCap === false ? '超限' : '未超限' }}
          </strong>
        </div>
        <p class="calc-note">{{ calc.waterBasis }}</p>
        <p v-if="calc.extra !== null" class="calc-note">
          按同口径 N、I 估算的新增淋洗水为 {{ num(calc.extra, 1) }} m³/(亩·年)。
        </p>
        <p v-else class="calc-note">
          未提供净作物需水 N 与正常施水 I：只给比例，不给亩均新增水量。
        </p>
        <p v-if="calc.blocked" class="calc-warn">
          {{ (calc.blocked_reasons || []).join('；') }}——盐分分级与产量潜力已阻断。
        </p>
      </section>

      <section class="calc-block">
        <h3>依据</h3>
        <button class="source-inline" @click="openSource('S-02')">
          <app-icon name="fileText" :size="15" />
          <span>S-02 · 土壤检测方法（待核对）</span>
          <app-icon name="chevronRight" :size="14" />
        </button>
        <p class="calc-note">计算为教学估算，不替代田间试验。系数与阈值需组员按正式文本核对。</p>
      </section>
    </div>
  </aside>
</template>

<script setup>
import { storeToRefs } from 'pinia'
import { useCaseStore } from '@/stores/useCaseStore'

const store = useCaseStore()
const { calc, calcOpen, plots, selectedPlot } = storeToRefs(store)
const { closeCalc, selectPlot, openSource, num } = store
</script>
