<template>
  <div class="soil-workbench">
    <header class="soil-header">
      <div class="soil-brand">
        <div class="soil-logo" aria-hidden="true">S</div>
        <div>
          <h1>盐碱化耕地土壤健康诊断与精准改良智能体</h1>
          <p>西北灌区 · {{ format(area) }} 亩玉米田 · {{ draft?.plots.length ?? '—' }} 地块 · 0–20 cm 耕层 · 两年期</p>
        </div>
      </div>
      <div class="header-actions">
        <div class="mode-switch" role="group" aria-label="供水情景">
          <button v-for="option in scenarioOptions" :key="option.value" type="button"
            :aria-pressed="draft?.scenario === option.value" :disabled="busy || !draft"
            @click="submit(option.value)">{{ option.label }}</button>
        </div>
        <button type="button" class="agent-entry" @click="openAgent">Agent 工作台 <span aria-hidden="true">↗</span></button>
      </div>
    </header>

    <main class="soil-content">
      <section class="summary" aria-label="关键结论">
        <article class="kpi">
          <p>可评价盐分</p><strong>{{ validPlots.length }} / {{ draft?.plots.length ?? '—' }}</strong>
          <small>以 ECe 测定方法和输入质控为准</small>
        </article>
        <article class="kpi">
          <p>额外淋洗上限</p><strong>{{ format(result?.water_cap) }} <span>m³/(亩·年)</span></strong>
          <small>{{ result?.scenario === 'reduced' ? '供水上限降低 25%' : '基础供水情景' }}</small>
        </article>
        <article class="kpi">
          <p>秸秆干基缺口</p><strong>{{ format(portfolio?.resources.straw.shortage_dry_t, 4) }} <span>t</span></strong>
          <small>按本次方案的两年投入核算</small>
        </article>
        <article class="kpi">
          <p>两年模拟费用</p><strong>{{ format(portfolio ? portfolio.total_cny / 10000 : null, 2) }} <span>万元</span></strong>
          <small>{{ portfolio ? `预算 ${format(portfolio.budget_cny / 10000, 2)} 万元 · ${portfolio.within_budget ? '预算内' : '超预算'}` : '待分析' }}</small>
        </article>
      </section>

      <div class="workspace">
        <form class="panel inputs" aria-label="输入数据" novalidate @submit.prevent="submit()">
          <header class="panel-h"><h2>输入数据</h2><span>教师基准可恢复</span></header>
          <div v-if="draft" class="panel-b">
            <fieldset :disabled="busy">
              <div class="scroll-x" role="region" aria-label="可编辑地块数据" tabindex="0">
                <table class="grid">
                  <thead><tr><th scope="col">地块</th>
                    <th v-for="field in plotFields" :key="field.key" scope="col">{{ field.label }}<small>{{ field.unit }}</small></th>
                    <th scope="col">排水</th>
                  </tr></thead>
                  <tbody><tr v-for="plot in draft.plots" :key="plot.id">
                    <th scope="row" class="plot-id">{{ plot.id }}</th>
                    <td v-for="field in plotFields" :key="field.key">
                      <input v-model.number="plot[field.key]" type="number" step="any" :aria-label="`${plot.id} ${field.label}`">
                    </td>
                    <td><select v-model="plot.drainage" :aria-label="`${plot.id} 排水`">
                      <option>较好</option><option>一般</option><option>较差</option>
                    </select></td>
                  </tr></tbody>
                </table>
              </div>

              <div class="param-grid">
                <label class="field">EC 测定方法
                  <select v-model="draft.ec_method" aria-label="EC 测定方法">
                    <option value="ECe_25C">ECe · 25℃饱和糊状土</option>
                    <option value="EC1:5">EC · 水土比 1:5</option>
                    <option :value="null">未提供测定方法</option>
                  </select>
                </label>
                <label v-for="field in settingFields" :key="field.key" class="field">
                  {{ field.label }}<input type="number" step="any" v-model.number="draft[field.key]" :aria-label="`${field.label}（${field.unit}）`">
                  <small>{{ field.unit }}</small>
                </label>
              </div>

              <details class="optional-fields">
                <summary>补测与估算参数</summary>
                <p>ESP、SAR、CEC 在教师案例中缺失。可填写补测值，也可留空。</p>
                <div class="scroll-x" role="region" aria-label="钠化补测指标" tabindex="0">
                  <table class="grid supplemental">
                    <thead><tr><th scope="col">地块</th><th v-for="field in sodicityFields" :key="field.key" scope="col">{{ field.label }}<small>{{ field.unit }}</small></th></tr></thead>
                    <tbody><tr v-for="plot in draft.plots" :key="plot.id">
                      <th scope="row" class="plot-id">{{ plot.id }}</th>
                      <td v-for="field in sodicityFields" :key="field.key">
                        <input v-model.number="plot[field.key]" type="number" step="any" :aria-label="`${plot.id} ${field.label}`">
                      </td>
                    </tr></tbody>
                  </table>
                </div>
                <div class="param-grid">
                  <label v-for="field in waterFields" :key="field.key" class="field">
                    {{ field.label }}<input type="number" step="any" v-model.number="draft[field.key]" :aria-label="`${field.label}（${field.unit}）`">
                    <small>{{ field.unit }}</small>
                  </label>
                </div>
              </details>

              <div class="btn-row">
                <button class="btn primary" type="submit">{{ busy ? '分析中…' : '重新分析' }}</button>
                <button class="btn" type="button" @click="restore">恢复教师默认</button>
                <button class="btn" type="button" :disabled="!result?.report_markdown || dirty" @click="exportReport">导出报告</button>
                <button class="btn" type="button" :disabled="!result?.report_markdown || dirty" @click="print">打印／导出 PDF</button>
              </div>
              <p class="analysis-feedback" :data-tone="feedback?.tone" role="status">{{ feedback?.text }}</p>
            </fieldset>
          </div>
          <div v-else class="panel-b">{{ loading ? '正在读取教师基准数据…' : '教师数据尚未载入。' }}
            <button v-if="!loading" class="btn" type="button" @click="store.init()">重试</button>
          </div>
        </form>

        <div class="results" :aria-busy="busy">
          <p v-if="analysisError" class="boundary" role="alert">{{ analysisError }}</p>
          <p v-else-if="blocked" class="boundary" role="alert">质控未通过，已停止定量分析。请按下方质控记录修正输入。</p>
          <p v-else-if="result?.qc.passed === false" class="boundary" role="status">EC 测定方法无法用于 ECe 分级，盐分诊断和相关建议受限。</p>
          <p v-if="result && constraintIssues.length" class="boundary" role="status">{{ constraintIssues.join('。') }}。</p>

          <section v-if="plots.length" class="section" aria-labelledby="soil-diag">
            <header><h2 id="soil-diag">分地块诊断</h2><span>选择地块查看依据与计算</span></header>
            <div class="section-b">
              <div class="plot-strip">
                <button v-for="p in plots" :key="p.id" type="button" class="plot-card"
                  :aria-pressed="p.id === selected?.id" @click="selectPlot(p.id)">
                  <span class="pc-top"><b>{{ p.id }}</b><span class="tag" :class="p.drainage_key === 'poor' || p.blocked ? 'warn' : 'ok'">{{ p.recommendation }}</span></span>
                  <span>{{ p.limits.join('、') || '需补测' }}</span>
                  <span class="pc-bar" aria-hidden="true"><i :style="{ width: p.ec_method_ok ? Math.min(100, p.ece / 8 * 100) + '%' : '0%' }"></i></span>
                  <span class="pc-num">ECe {{ format(p.ec_method_ok ? p.ece : null, 2) }} <span>{{ p.salt_class }}</span></span>
                </button>
              </div>
              <div class="scroll-x table-gap" role="region" aria-label="地块诊断结果" tabindex="0">
                <table class="data-table">
                  <thead><tr><th scope="col">地块</th><th scope="col">ECe (dS/m)</th><th scope="col">相对产量潜力</th><th scope="col">盐分等级</th><th scope="col">钠化</th><th scope="col">排水</th><th scope="col">主要限制</th></tr></thead>
                  <tbody><tr v-for="p in plots" :key="p.id">
                    <th scope="row">{{ p.id }}</th><td>{{ format(p.ec_method_ok ? p.ece : null, 2) }}</td>
                    <td>{{ p.yield_potential == null ? '—' : format(p.yield_potential, 1) + '%' }}</td>
                    <td>{{ p.salt_class }}</td><td>{{ p.sodicity }}</td><td>{{ p.drainage }}</td><td>{{ p.limits.join('、') || '—' }}</td>
                  </tr></tbody>
                </table>
              </div>
              <p class="boundary">相对产量潜力仅反映盐分胁迫。出苗率用于描述现状，ESP、SAR 和 CEC 缺失时钠化待测。</p>
            </div>
          </section>

          <section v-if="liveWaterSalt" class="section" aria-labelledby="soil-water-salt">
            <header>
              <h2 id="soil-water-salt">水盐核算 <span class="tag warn">教学情景模拟 · 实时</span></h2>
              <span>ET {{ format(waterSaltSettings.etMm) }} mm · ECw {{ format(draft.ecw, 3) }} dS/m · 上限 {{ format(previewCap) }} m³/(亩·年)</span>
            </header>
            <div class="section-b">
              <div class="scroll-x" role="region" aria-label="实时水盐核算" tabindex="0">
                <table class="data-table water-salt-table">
                  <thead><tr>
                    <th scope="col">地块</th><th scope="col">土重 (t/亩)</th><th scope="col">盐库 (kg/亩)</th>
                    <th scope="col">LR</th><th scope="col">Wm (m³/亩)</th><th scope="col">Wr (m³/亩)</th>
                    <th scope="col">W (m³/亩)</th><th scope="col">净排盐 (kg/亩·年)</th>
                    <th scope="col">两年 ECe（模拟）</th><th scope="col">情景达标</th>
                  </tr></thead>
                  <tbody><tr v-for="row in liveWaterSalt.rows" :key="row.id">
                    <th scope="row">{{ row.id }}</th><td>{{ fixed(row.soil, 1) }}</td><td>{{ fixed(row.salt, 0) }}</td>
                    <td>{{ fixed(row.lr, 3) }}</td><td>{{ fixed(row.wm, 1) }}</td><td>{{ fixed(row.wr, 1) }}</td>
                    <td>{{ fixed(row.water, 1) }} <span v-if="row.capped" class="tag warn">封顶</span></td>
                    <td>{{ fixed(row.net, 1) }}</td><td>{{ fixed(row.eceAfterTwoYears, 2) }}</td>
                    <td><span v-if="row.reachesTarget !== undefined" class="tag" :class="row.reachesTarget ? 'ok' : 'bad'">
                      {{ row.reachesTarget ? '达标' : '未达' }}
                    </span><span v-else>—</span></td>
                  </tr></tbody>
                  <tfoot><tr>
                    <th scope="row">合计</th><td colspan="5">两年模拟总用水</td>
                    <td>{{ liveWaterSalt.totalTwoYearWater === null ? '—' : fixed(liveWaterSalt.totalTwoYearWater / 10000, 2) + ' 万 m³' }}</td>
                    <td>—</td><td>—</td><td>{{ liveWaterSalt.calculatedCount ? `${liveWaterSalt.reachedCount}/${liveWaterSalt.calculatedCount}` : '—' }}</td>
                  </tr></tfoot>
                </table>
              </div>
              <p v-if="draft.ec_method !== 'ECe_25C'" class="boundary">需确认 EC 测定方法为 25℃ 饱和糊状土浸提，才能计算盐库与淋洗量。</p>
              <p v-else-if="liveWaterSalt.calculatedCount < draft.plots.length" class="boundary">部分结果无法计算。请检查输入范围，以及排水 EC 是否大于 ECw、5 × 目标 ECe 是否大于 ECw。合计仅含可计算地块。</p>
              <p class="boundary">按原稿 W = min(上限, max(Wm, Wr)) 模拟。净排盐 ≤ 0 时，表中保留初始 ECe；模型未模拟积盐。这些预测值仅供教学情景比较，方案用水见下方台账。</p>
              <details class="optional-fields">
                <summary>调整水盐模拟假设</summary>
                <div class="param-grid">
                  <label class="field">年作物需水 ET（mm）
                    <input v-model.number="waterSaltSettings.etMm" type="number" min="0" step="any" aria-label="年作物需水 ET（mm）">
                  </label>
                </div>
                <div class="scroll-x table-gap" role="region" aria-label="分地块水盐模拟假设" tabindex="0">
                  <table class="grid supplemental">
                    <thead><tr><th scope="col">地块</th><th scope="col">目标 ECe (dS/m)</th><th scope="col">排水 EC (dS/m)</th></tr></thead>
                    <tbody><tr v-for="(setting, id) in waterSaltSettings.plots" :key="id">
                      <th scope="row">{{ id }}</th>
                      <td><input v-model.number="setting.target" type="number" min="0" step="any" :aria-label="`${id} 模拟目标 ECe`"></td>
                      <td><input v-model.number="setting.drainageEc" type="number" min="0" step="any" :aria-label="`${id} 模拟排水 EC`"></td>
                    </tr></tbody>
                  </table>
                </div>
              </details>
            </div>
          </section>

          <section v-if="portfolio" class="section" aria-labelledby="soil-water">
            <header><h2 id="soil-water">方案用水台账</h2><span>最近一次分析 · {{ portfolio.water_basis }}</span></header>
            <div class="section-b">
              <div class="scroll-x" role="region" aria-label="淋洗核算结果" tabindex="0">
                <table class="data-table">
                  <thead><tr><th scope="col">地块</th><th scope="col">干土质量 (t)</th><th scope="col">LR</th><th scope="col">第 1 年拟投水 (m³)</th><th scope="col">第 2 年拟投水 (m³)</th></tr></thead>
                  <tbody><tr v-for="p in plots" :key="p.id">
                    <th scope="row">{{ p.id }}</th><td>{{ format(p.calculation.mass_t, 2) }}</td>
                    <td>{{ format(result.water.LR, 4) }}</td>
                    <td>{{ format(waterFor(p.id, 1), 2) }}</td><td>{{ format(waterFor(p.id, 2), 2) }}</td>
                  </tr></tbody>
                </table>
              </div>
              <p class="boundary">{{ result.water.lr_basis }}。{{ result.water.needs_net_demand ? '未提供净作物需水量与正常施水量，拟投水为学生模拟。' : `根据已填水量估算，新增量为 ${format(result.water.extra_m3_per_mu_year, 2)} m³/(亩·年)。` }}</p>
            </div>
          </section>

          <section v-if="selected" class="section" aria-labelledby="soil-detail">
            <header><h2 id="soil-detail">四段式输出 · {{ selected.id }}</h2><span>{{ selected.judgement }}</span></header>
            <div class="section-b four">
              <article><h3>依据</h3><ul><li>{{ selected.route }}</li><li>触发规则 {{ selected.triggered_rule_ids.join('、') || '—' }}</li></ul></article>
              <article class="calc"><h3>计算</h3><dl>
                <dt>改良面积</dt><dd>{{ format(selected.calculation.area_m2, 2) }} m²</dd>
                <dt>改良深度</dt><dd>{{ format(selected.calculation.depth_m, 2) }} m</dd>
                <dt>干土质量</dt><dd>{{ format(selected.calculation.mass_t, 2) }} t</dd>
              </dl></article>
              <article><h3>限制</h3><ul><li>{{ selected.limits.join('、') || '按补测结果判断' }}</li>
                <li v-if="selected.missing.length">待核 {{ selected.missing.join('、') }}</li>
              </ul></article>
              <article><h3>下一步</h3><ul><li v-for="condition in selected.preconditions" :key="condition">{{ condition }}</li></ul></article>
            </div>
          </section>

          <section v-if="result && routeList.length" class="section" aria-labelledby="soil-routes">
            <header><h2 id="soil-routes">改良路线比较</h2><span>两年模拟费用</span></header>
            <div class="section-b">
              <div class="scheme-grid">
                <article v-for="route in routeList" :key="route.id" class="scheme">
                  <div class="scheme-head"><h3>{{ route.id }} · {{ route.name }}</h3><span class="tag warn">{{ route.displaySuitability }}</span></div>
                  <p>{{ route.measures }}</p><dl><dt>候选地块</dt><dd>{{ route.plots }}</dd>
                    <dt>两年费用</dt><dd>{{ format(route.ledger.total_cny, 2) }} 元</dd></dl>
                  <p class="risk">{{ route.precondition }}</p>
                </article>
              </div>
              <p class="boundary">{{ result.decision }}</p>
            </div>
          </section>

          <section v-if="portfolio" class="section" aria-labelledby="soil-cost">
            <header><h2 id="soil-cost">推荐方案投入清单</h2><span>{{ portfolio.within_budget ? '预算内' : '超预算' }} · 学生模拟</span></header>
            <div class="section-b">
              <div class="cost-wrap">
                <div class="scroll-x" role="region" aria-label="费用明细" tabindex="0">
                  <table class="data-table compact-data">
                    <thead><tr><th scope="col">费用科目</th><th scope="col">金额（元）</th></tr></thead>
                    <tbody><tr v-for="(value, key) in portfolio.fees_cny" :key="key"><th scope="row">{{ portfolio.fee_labels[key] }}</th><td>{{ format(value, 2) }}</td></tr></tbody>
                    <tfoot><tr><th scope="row">两年合计</th><td>{{ format(portfolio.total_cny, 2) }}</td></tr></tfoot>
                  </table>
                </div>
                <div class="cost-visual">
                  <article v-for="(value, key) in portfolio.fees_cny" :key="key">
                    <span>{{ portfolio.fee_labels[key] }}</span><span class="track" aria-hidden="true"><i :style="{ width: (portfolio.total_cny ? value / portfolio.total_cny * 100 : 0) + '%' }"></i></span>
                    <b>{{ format(value, 2) }}</b>
                  </article>
                </div>
              </div>
              <div class="scroll-x table-gap" role="region" aria-label="资源供需" tabindex="0">
                <table class="data-table compact-data">
                  <thead><tr><th scope="col">资源（干基）</th><th scope="col">供应 (t)</th><th scope="col">需求 (t)</th><th scope="col">缺口 (t)</th></tr></thead>
                  <tbody><tr v-for="(resource, key) in portfolio.resources" :key="key">
                    <th scope="row">{{ key === 'straw' ? '秸秆' : '腐熟粪肥' }}</th><td>{{ format(resource.supply_dry_t, 4) }}</td>
                    <td>{{ format(resource.demand_dry_t, 4) }}</td><td>{{ format(resource.shortage_dry_t, 4) }}</td>
                  </tr></tbody>
                </table>
              </div>
              <p class="boundary">{{ portfolio.basis }}</p>
            </div>
          </section>

          <details v-if="portfolio" class="block">
            <summary>分地块两年安排与监测</summary>
            <div class="inner"><PlanPanel /></div>
          </details>
          <details v-if="result?.qc" class="block" :open="qcErrors.length > 0">
            <summary>输入质控记录 <span>{{ qcErrors.length }} 项录入问题</span></summary>
            <div class="inner">
              <ul class="qc-list">
                <li v-for="(error, i) in qcErrors" :key="i" class="qc-error">{{ error.plot_id === 'all' ? '全案例' : error.plot_id }} · {{ fieldName(error.field) }} · {{ issueLabels[error.issue] || error.issue }}</li>
                <li v-for="check in result.qc.checks" :key="check.item"><b>{{ check.item }} · {{ check.result }}</b> {{ check.detail }}</li>
              </ul>
            </div>
          </details>
          <details v-if="selected" class="block">
            <summary>规则记录 · {{ selected.id }}</summary>
            <div class="inner"><ul class="qc-list">
              <li v-for="rule in selected.rule_results" :key="rule.rule_id"><b>{{ rule.rule_id }} · {{ rule.name }}</b>
                <span>{{ rule.conclusion }}</span><small v-if="rule.evidence.length">依据 {{ rule.evidence.join('、') }}</small>
              </li>
            </ul></div>
          </details>
          <details class="block">
            <summary>数据依据与适用边界</summary>
            <div class="inner">
              <ul class="qc-list"><li v-for="source in sources" :key="source.id">
                <button type="button" class="btn" @click="openSource(source.id)">{{ source.title }}</button><span>{{ source.status }}</span>
              </li></ul>
              <button type="button" class="btn table-gap" @click="openTestPlan">查看待补测项目</button>
              <p class="boundary">教学案例用于比较改良情景。模拟费用和投水量不能替代实测或工程处方。</p>
            </div>
          </details>
        </div>
      </div>
    </main>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import PlanPanel from '@/components/PlanPanel.vue'
import { defaultWaterSaltSettings, previewWaterSalt } from '@/data/waterSaltPreview'
import { useCaseStore } from '@/stores/useCaseStore'

const store = useCaseStore()
const { analysis, analysisLoading, analysisError, inputs, defaults, loading, selectedPlot, qcErrors, sources, routeList, constraintIssues } = storeToRefs(store)
const { applyInputs, selectPlot, openAgent, openSource, openTestPlan, exportReport } = store

const plotFields = [
  { key: 'area_mu', label: '面积', unit: '亩' },
  { key: 'ph', label: 'pH', unit: '1:2.5' },
  { key: 'ece', label: 'ECe', unit: 'dS/m' },
  { key: 'om', label: '有机质', unit: 'g/kg' },
  { key: 'bd', label: '容重', unit: 'g/cm³' },
  { key: 'emergence', label: '出苗率', unit: '%' },
]
const settingFields = [
  { key: 'ecw', label: '灌溉水 ECw', unit: 'dS/m' },
  { key: 'planned_water_m3_mu_year', label: '模拟拟投水', unit: 'm³/(亩·年)' },
  { key: 'budget_cny', label: '两年预算', unit: '元' },
  { key: 'straw_supply_t', label: '秸秆供应', unit: 't 干物质' },
  { key: 'manure_supply_t', label: '粪肥供应', unit: 't 干物质' },
]
const sodicityFields = [
  { key: 'esp', label: 'ESP', unit: '%' },
  { key: 'sar', label: 'SAR', unit: '' },
  { key: 'cec', label: 'CEC', unit: 'cmol(+)/kg' },
]
const waterFields = [
  { key: 'target_ece', label: '目标 ECe', unit: 'dS/m' },
  { key: 'net_crop_water_m3_mu_year', label: '净作物需水量', unit: 'm³/(亩·年)' },
  { key: 'normal_irrigation_m3_mu_year', label: '已有正常施水量', unit: 'm³/(亩·年)' },
]
const scenarioOptions = [
  { value: 'base', cap: 40, label: '基础供水 40' },
  { value: 'reduced', cap: 30, label: '限水 30' },
]
const issueLabels = { missing: '缺失', negative: '负值', non_finite: '非有限值', not_number: '非数值', out_of_range: '越界', enum_invalid: '取值不在选项内', enum_conflict: '取值冲突', unit_mismatch: '单位不符', method_missing: '测定方法缺失', method_not_ECe: '测定方法不是 ECe', invalid: '取值非法', duplicate: '编号重复' }
const fieldsByKey = Object.fromEntries([...plotFields, ...settingFields, ...sodicityFields, ...waterFields].map(field => [field.key, field.label]))
const fieldName = field => fieldsByKey[field] || ({ ec_method: 'EC 测定方法', drainage: '排水', plots: '地块数据', water: '用水参数' })[field] || field

const draft = ref(null)
const waterSaltSettings = ref(defaultWaterSaltSettings())
const previewCap = computed(() => scenarioOptions.find(option => option.value === draft.value?.scenario)?.cap)
const liveWaterSalt = computed(() => draft.value ? previewWaterSalt(draft.value, waterSaltSettings.value, previewCap.value) : null)
const copy = value => JSON.parse(JSON.stringify(value))
watch(inputs, value => { draft.value = value ? copy(value) : null }, { immediate: true })
const dirty = computed(() => JSON.stringify(draft.value) !== JSON.stringify(inputs.value))
const result = computed(() => analysisError.value ? null : analysis.value)
const plots = computed(() => result.value?.plots ?? [])
const validPlots = computed(() => plots.value.filter(plot => plot.ec_method_ok))
const selected = computed(() => plots.value.find(plot => plot.id === selectedPlot.value) || plots.value[0])
const portfolio = computed(() => result.value?.portfolio)
const blocked = computed(() => result.value?.status === 'invalid')
const busy = computed(() => loading.value || analysisLoading.value)
const lastRun = ref(null)
const feedback = computed(() => {
  if (busy.value) return { tone: 'pending', text: '正在重新分析…' }
  if (analysisError.value) return { tone: 'error', text: `分析失败：${analysisError.value}。可重新分析重试。` }
  if (dirty.value) return { tone: 'pending', text: '水盐表随输入实时更新。点击“重新分析”更新正式方案和报告。' }
  if (!lastRun.value) return null

  const { time, restored } = lastRun.value
  if (blocked.value) return { tone: 'error', text: `${time} 质控未通过。请检查质控记录后重试。` }
  if (result.value?.qc.passed === false) {
    return { tone: 'pending', text: `${time} 分析完成。测定方法需核实，相关结果受限。` }
  }
  if (constraintIssues.value.length) {
    return { tone: 'pending', text: `${time} 分析完成。请查看结果区的约束提示。` }
  }
  const message = restored ? '已恢复教师基准并重新分析。' : '重新分析完成，已显示本次结果。'
  return { tone: 'success', text: `${time} ${message}` }
})
const area = computed(() => portfolio.value?.area_mu ?? inputs.value?.plots.reduce((total, plot) => total + (Number(plot.area_mu) || 0), 0))

function format(value, decimals = 0) {
  return typeof value === 'number' && Number.isFinite(value)
    ? value.toLocaleString('zh-CN', { maximumFractionDigits: decimals })
    : '—'
}

function fixed(value, decimals) {
  return Number.isFinite(value) ? value.toFixed(decimals) : '—'
}

function waterFor(id, year) {
  return portfolio.value?.rows.find(row => row.plot_id === id && row.year === year)?.planned_water_m3
}

function submit(scenario = draft.value?.scenario) {
  if (busy.value || !draft.value) return
  const payload = copy(draft.value)
  payload.scenario = scenario
  for (const field of [...settingFields, ...waterFields]) {
    if (payload[field.key] === '') payload[field.key] = null
  }
  for (const plot of payload.plots) {
    for (const field of [...plotFields, ...sodicityFields]) {
      if (plot[field.key] === '') plot[field.key] = null
    }
  }
  return runAnalysis(payload)
}

function restore() {
  if (busy.value || !defaults.value) return
  waterSaltSettings.value = defaultWaterSaltSettings()
  return runAnalysis(defaults.value, true)
}

async function runAnalysis(payload, restored = false) {
  const response = await applyInputs(payload, { notify: false })
  if (response) {
    const time = new Date().toLocaleTimeString('zh-CN', { hour12: false })
    lastRun.value = { time, restored }
  }
  return response
}

function print() {
  window.print()
}
</script>

<style scoped src="@/styles/soil-workbench.css"></style>
