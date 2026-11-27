<template>
  <section class="tab-panel">
    <div class="mini-kpi-grid">
      <article class="mini-kpi"><strong>{{ stats.plotCount }}</strong><span>地块记录</span></article>
      <article class="mini-kpi"><strong>{{ stats.checkedFields }}</strong><span>质控检查项</span></article>
      <article class="mini-kpi" :class="{ warn: stats.errorCount > 0 }"><strong>{{ stats.errorCount }}</strong><span>质控问题</span></article>
      <article class="mini-kpi"><strong>{{ stats.missingCount }}</strong><span>数据缺口（ESP/SAR 等）</span></article>
    </div>

    <section class="card">
      <header class="card-head">
        <div><h3>质控与缺失检查</h3><p>单位、缺失、负值、非有限值、越界、枚举与方法口径</p></div>
        <span class="cell-tag" :class="stats.passed ? 'tag-green' : 'tag-red'">{{ stats.passed ? '通过' : '未通过' }}</span>
      </header>
      <table class="data-table">
        <thead><tr><th>检查项</th><th>结果</th><th>说明</th><th>处理</th></tr></thead>
        <tbody>
          <tr v-for="q in qc" :key="q.item">
            <td class="strong">{{ q.item }}</td>
            <td><span class="cell-tag" :class="q.level === 'ok' ? 'tag-green' : q.level === 'warn' ? 'tag-amber' : 'tag-blue'">{{ q.result }}</span></td>
            <td>{{ q.detail }}</td>
            <td class="muted">{{ q.action }}</td>
          </tr>
          <tr v-if="!qc.length">
            <td colspan="4" class="muted">暂无质控结果，请先完成一次分析。</td>
          </tr>
        </tbody>
      </table>
    </section>

    <section v-if="errors.length" class="card">
      <header class="card-head">
        <div><h3>质控错误清单</h3><p>逐条修正后点击「重新分析」</p></div>
        <button class="link-btn" @click="openInputEditor">编辑输入 <app-icon name="arrowRight" :size="13" /></button>
      </header>
      <table class="data-table compact">
        <thead><tr><th>地块</th><th>字段</th><th>问题</th><th>取值</th></tr></thead>
        <tbody>
          <tr v-for="(e, i) in errors" :key="i">
            <td class="strong">{{ e.plot_id }}</td>
            <td class="mono">{{ e.field }}</td>
            <td><span class="cell-tag tag-red">{{ issueLabel(e.issue) }}</span></td>
            <td class="muted">{{ e.value === undefined || e.value === null ? '—' : e.value }}</td>
          </tr>
        </tbody>
      </table>
    </section>

    <section class="card">
      <header class="card-head">
        <div><h3>数据来源分层</h3><p>教师数据不覆盖、模拟数据单独标注</p></div>
      </header>
      <div class="provenance-row">
        <span class="provenance-chip teacher">教师给定 · 不覆盖</span>
        <span class="provenance-chip retrieved">检索资料 · 待组员补充</span>
        <span class="provenance-chip simulated">学生模拟 · 单价/产率/拟投水</span>
      </div>
      <p class="note-text">参数表需记录单位、干湿基、适用范围与出处；标准阈值仍需组员逐条核对后替换。</p>
    </section>
  </section>
</template>

<script setup>
import { storeToRefs } from 'pinia'
import { useCaseStore } from '@/stores/useCaseStore'

const store = useCaseStore()
const { qc, qcErrors, qcStats } = storeToRefs(store)
const { openInputEditor } = store

const errors = qcErrors
const stats = qcStats

const ISSUE_LABEL = {
  missing: '缺失',
  negative: '负值',
  non_finite: '非有限值',
  not_number: '非数值',
  out_of_range: '越界',
  enum_invalid: '枚举非法',
  enum_conflict: '枚举冲突',
  unit_mismatch: '单位不符',
  method_not_ECe: '方法非 ECe',
  method_missing: '方法缺失',
  invalid: '取值非法',
  duplicate: '编号重复',
}
const issueLabel = code => ISSUE_LABEL[code] || code
</script>
