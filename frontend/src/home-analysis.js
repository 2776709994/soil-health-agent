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
    <div class="soil-analysis-sections" hidden></div>
    <p id="soil-analysis-next" hidden><strong>下一步</strong> <span></span></p>
  </div>
`

const button = panel.querySelector('#reanalyzeSoil')
const status = panel.querySelector('#soil-analysis-status')
const exportButton = panel.querySelector('#exportSoilPlan')
const exportStatus = panel.querySelector('#soil-export-status')
const recordsLink = panel.querySelector('.soil-record-link')
const result = panel.querySelector('.soil-analysis-result')
const sectionsPanel = result.querySelector('.soil-analysis-sections')
const legacyNext = result.querySelector('#soil-analysis-next')
const sectionNames = { basis: '依据', calculation: '计算', limitations: '限制', next_steps: '下一步' }
let analyzed = null
let busy = false
let exporting = false
let error = ''

function currentSnapshot() {
  return window.soilAnalysisSnapshot?.()
}

function renderAnswer(answer) {
  panel.querySelector('#soil-analysis-summary').textContent = answer.summary
  sectionsPanel.hidden = !answer.sections
  legacyNext.hidden = Boolean(answer.sections)
  if (!answer.sections) {
    legacyNext.querySelector('span').textContent = answer.next_steps
    return
  }

  sectionsPanel.replaceChildren(...Object.entries(sectionNames).map(([key, title]) => {
    const section = document.createElement('section')
    const heading = document.createElement('h4')
    const list = document.createElement('ul')
    heading.textContent = title
    const items = answer.sections[key]
    const guidance = key === 'next_steps' && answer.next_steps && !items.includes(answer.next_steps)
      ? [...items, answer.next_steps]
      : items
    for (const item of guidance) {
      const row = document.createElement('li')
      row.textContent = item
      list.append(row)
    }
    section.append(heading, list)
    return section
  }))
}

function render() {
  const current = currentSnapshot()
  const invalid = Boolean(current?.halted?.input)
  const stale = analyzed && analyzed.snapshot !== JSON.stringify(current)
  button.disabled = busy || !current || invalid
  exportButton.disabled = exporting || !current || invalid
  exportButton.textContent = current?.halted?.diagnosis ? '导出质控记录'
    : current?.checkpoints?.d3?.status === 'passed' ? '导出两年方案' : '导出调整建议'
  recordsLink.hidden = !analyzed?.answer.record_id
  button.textContent = busy ? '正在分析…' : '重新分析'

  const message = busy
    ? 'Agent 正在解读提交时的条件。'
    : invalid
      ? `请先修正输入质控记录标出的项目。${stale ? '下方文字对应上一组条件。' : ''}`
      : analyzed
        ? (stale ? '条件已改动。下方文字对应上一组条件，请重新分析。' : '分析已更新并已保存。')
        : '表格随输入即时更新。点击重新分析可生成当前条件下的方案说明。'
  status.textContent = error ? `${error} ${message}` : message
  status.classList.toggle('analysis-error', Boolean(error) || invalid)
  result.hidden = !analyzed
  if (!analyzed) return

  document.querySelectorAll('[data-analysis-route]').forEach(note => {
    note.textContent = analyzed.answer.routes[note.dataset.analysisRoute]
    note.hidden = false
  })
}

document.addEventListener('soil-analysis-change', render)
button.addEventListener('click', async () => {
  const current = currentSnapshot()
  if (busy || !current || current.halted?.input) return
  const snapshot = JSON.stringify(current)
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
    renderAnswer(answer)
  } catch (err) {
    error = err.message
  } finally {
    busy = false
    render()
  }
})
exportButton.addEventListener('click', async () => {
  const snapshot = currentSnapshot()
  if (!snapshot || snapshot.halted?.input || exporting) return
  exporting = true
  exportStatus.textContent = '正在导出…'
  render()
  try {
    const recordId = analyzed?.snapshot === JSON.stringify(snapshot) ? analyzed.answer.record_id : undefined
    await downloadGroupReport({ snapshot, record_id: recordId })
    exportStatus.textContent = '文件已生成。'
  } catch (err) {
    exportStatus.textContent = err.message
  } finally {
    exporting = false
    render()
  }
})
render()
