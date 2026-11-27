import { request } from './api/analysis.js'
import { downloadGroupReport } from './api/groupScenario.js'
import './styles/home-analysis.css'

const panel = document.getElementById('soil-analysis')
panel.innerHTML = `
  <div class="soil-analysis-actions">
    <button class="btn no-print" type="button" id="reanalyzeSoil">重新分析</button>
    <button class="btn no-print" type="button" id="exportSoilPlan">导出两年方案</button>
    <a class="soil-record-link no-print" href="./agent.html#records" hidden>查看诊断记录</a>
    <p id="soil-analysis-status" role="status"></p>
    <p id="soil-export-status" role="status"></p>
  </div>
  <div class="soil-analysis-result" hidden>
    <h3>Agent 分析</h3>
    <p id="soil-analysis-summary"></p>
    <p><strong>下一步</strong> <span id="soil-analysis-next"></span></p>
  </div>
`

const button = panel.querySelector('#reanalyzeSoil')
const status = panel.querySelector('#soil-analysis-status')
const exportButton = panel.querySelector('#exportSoilPlan')
const exportStatus = panel.querySelector('#soil-export-status')
const recordsLink = panel.querySelector('.soil-record-link')
const result = panel.querySelector('.soil-analysis-result')
let analyzed = null
let busy = false
let exporting = false
let error = ''

function currentSnapshot() {
  const snapshot = window.soilAnalysisSnapshot?.()
  return snapshot ? JSON.stringify(snapshot) : ''
}

function render() {
  const current = currentSnapshot()
  const stale = analyzed && analyzed.snapshot !== current
  button.disabled = busy || !current
  exportButton.disabled = exporting || !current
  recordsLink.hidden = !analyzed?.answer.record_id
  button.textContent = busy ? '正在分析…' : '重新分析'

  const message = busy
    ? 'Agent 正在解读提交时的条件。'
    : analyzed
      ? (stale ? '条件已改动。下方文字对应上一组条件，请重新分析。' : '分析已更新并已保存。')
      : '表格随输入即时更新。点击重新分析可生成当前条件下的方案说明。'
  status.textContent = error ? `${error} ${message}` : message
  status.classList.toggle('analysis-error', Boolean(error))
  result.hidden = !analyzed
  if (!analyzed) return

  panel.querySelector('#soil-analysis-summary').textContent = analyzed.answer.summary
  panel.querySelector('#soil-analysis-next').textContent = analyzed.answer.next_steps
  document.querySelectorAll('[data-analysis-route]').forEach(note => {
    note.textContent = analyzed.answer.routes[note.dataset.analysisRoute]
    note.hidden = false
  })
}

document.addEventListener('soil-analysis-change', render)
button.addEventListener('click', async () => {
  const snapshot = currentSnapshot()
  if (busy || !snapshot) return
  busy = true
  error = ''
  render()
  try {
    const answer = await request('/api/home-analysis', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: snapshot,
    })
    analyzed = { snapshot, answer }
  } catch (err) {
    error = err.message
  } finally {
    busy = false
    render()
  }
})
exportButton.addEventListener('click', async () => {
  const snapshot = currentSnapshot()
  if (!snapshot || exporting) return
  exporting = true
  exportStatus.textContent = '正在导出方案…'
  render()
  try {
    const recordId = analyzed?.snapshot === snapshot ? analyzed.answer.record_id : undefined
    await downloadGroupReport({ snapshot: JSON.parse(snapshot), record_id: recordId })
    exportStatus.textContent = '两年方案已生成。'
  } catch (err) {
    exportStatus.textContent = err.message
  } finally {
    exporting = false
    render()
  }
})
render()
