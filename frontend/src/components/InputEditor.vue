<template>
  <el-dialog
    v-model="open"
    title="编辑结构化输入"
    width="780px"
    class="input-editor"
    :close-on-click-modal="false"
    append-to-body
  >
    <div v-if="draft" class="editor-body">
      <p class="editor-hint">
        应用后会重新计算。可随时恢复教师给定的初始数据。
        标 <span class="editor-sim">学生模拟</span> 的参数需在报告中另行说明依据。
      </p>

      <div class="editor-grid">
        <label>供水情景</label>
        <el-select v-model="draft.scenario" size="small">
          <el-option label="基础供水 40 m³/(亩·年)" value="base" />
          <el-option label="供水上限 −25% · 30 m³/(亩·年)" value="reduced" />
        </el-select>

        <label>EC 测定方法</label>
        <el-select v-model="method" size="small">
          <el-option label="ECe · 25℃饱和糊状土浸提" value="ECe_25C" />
          <el-option label="EC 1:5 · 水土比 1:5" value="EC1:5" />
          <el-option label="未提供测定方法" value="" />
        </el-select>

        <label>秸秆供应（干基 t）</label>
        <el-input-number v-model="draft.straw_supply_t" :min="0" :max="100000" :step="1" size="small" />

        <label>粪肥供应（干基 t）</label>
        <el-input-number v-model="draft.manure_supply_t" :min="0" :max="100000" :step="1" size="small" />

        <label>拟投水（m³/(亩·年)）</label>
        <el-input-number v-model="draft.planned_water_m3_mu_year" :min="0" :max="10000" :step="1" size="small" />

        <label>两年预算（万元）</label>
        <el-input-number v-model="budgetWan" :min="0" :max="10000" :step="1" size="small" />
      </div>

      <table class="data-table compact editor-table">
        <thead>
          <tr>
            <th>地块</th>
            <th>ECe (dS/m)</th>
            <th>排水</th>
            <th>面积（亩）</th>
            <th>pH</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="plot in draft.plots" :key="plot.id">
            <td class="strong">{{ plot.id }}</td>
            <td>
              <el-input-number
                v-model="plot.ece"
                :min="0"
                :max="60"
                :precision="1"
                :step="0.1"
                :value-on-clear="null"
                size="small"
                controls-position="right"
              />
            </td>
            <td>
              <el-select v-model="plot.drainage" size="small">
                <el-option label="较好" value="较好" />
                <el-option label="一般" value="一般" />
                <el-option label="较差" value="较差" />
              </el-select>
            </td>
            <td>
              <el-input-number v-model="plot.area_mu" :min="0" :max="5000" :step="1" size="small" />
            </td>
            <td>
              <el-input-number v-model="plot.ph" :min="3" :max="11" :precision="1" :step="0.1" size="small" />
            </td>
          </tr>
        </tbody>
      </table>

      <p class="editor-hint">
        ESP、SAR、CEC、排水去向与水质不在本表内：缺失时引擎会阻断钠化判定与石膏定量，并保留实施前置条件。
        <button class="link-btn" @click="openTestPlan">查看补测建议</button>
      </p>

      <div v-if="errors.length" class="editor-errors">
        <strong>当前质控问题 {{ errors.length }} 条</strong>
        <ul>
          <li v-for="(e, i) in errors.slice(0, 8)" :key="i">
            {{ e.plot_id }} · {{ e.field }} · {{ issueLabel(e.issue) }}<span v-if="e.value !== undefined">（{{ e.value }}）</span>
          </li>
        </ul>
        <p v-if="errors.length > 8">仅显示前 8 条，完整清单见「数据与质控」。</p>
      </div>
    </div>

    <template #footer>
      <div class="editor-foot">
        <el-button size="small" :disabled="analysisLoading" @click="restore">恢复教师默认</el-button>
        <span class="editor-foot-gap"></span>
        <el-button size="small" :disabled="analysisLoading" @click="open = false">取消</el-button>
        <el-button type="primary" size="small" :loading="analysisLoading" @click="submit">
          应用并重新分析
        </el-button>
      </div>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useCaseStore } from '@/stores/useCaseStore'

const store = useCaseStore()
const { inputEditorOpen, inputs, analysisLoading, qcErrors, defaults } = storeToRefs(store)
const { applyInputs, resetInputs, openTestPlan } = store

const draft = ref(null)
const method = ref('ECe_25C')
const budgetWan = ref(60)

const open = computed({
  get: () => inputEditorOpen.value,
  set: value => {
    if (value) inputEditorOpen.value = true
    else store.closeInputEditor()
  },
})

const errors = computed(() => qcErrors.value || [])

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

const clone = value => (value == null ? null : JSON.parse(JSON.stringify(value)))

const hydrate = () => {
  const source = inputs.value || defaults.value
  if (!source) {
    draft.value = null
    return
  }
  draft.value = clone(source)
  draft.value.plots = (draft.value.plots || []).map(p => ({
    ...p,
    ece: p.ece ?? null,
    drainage: p.drainage || '一般',
    area_mu: p.area_mu ?? 0,
    ph: p.ph ?? 8.5,
  }))
  method.value = draft.value.ec_method ?? ''
  budgetWan.value = Math.round(((draft.value.budget_cny || 0) / 10000) * 100) / 100
}

watch(inputEditorOpen, value => {
  if (value) hydrate()
})

const submit = () => {
  if (!draft.value) return
  const next = clone(draft.value)
  next.ec_method = method.value || null
  next.budget_cny = Math.round(Number(budgetWan.value || 0) * 10000)
  next.planned_water_m3_mu_year = Number(next.planned_water_m3_mu_year ?? 0)
  next.straw_supply_t = Number(next.straw_supply_t ?? 0)
  next.manure_supply_t = Number(next.manure_supply_t ?? 0)
  applyInputs(next)
}

const restore = async () => {
  await resetInputs()
  hydrate()
}
</script>
