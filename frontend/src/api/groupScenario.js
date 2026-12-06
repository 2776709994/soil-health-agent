import { request } from './analysis.js'

export const homeScenarioKey = 'soil-scenario-v1'

export function readHomeScenario() {
  const current = window.soilAnalysisSnapshot?.()
  if (current) return current
  try {
    const saved = JSON.parse(sessionStorage.getItem(homeScenarioKey) || localStorage.getItem(homeScenarioKey))
    return saved?.snapshot?.params && Array.isArray(saved.snapshot.schemes) ? saved.snapshot : null
  } catch {
    return null
  }
}

export function scenarioLabel(snapshot) {
  const { ECw, waterCap, budget } = snapshot.params
  return 'ECw ' + (ECw ?? '待填') + ' dS/m · 水量上限 ' + (waterCap ?? '待填') + ' m³/(亩·年) · 预算 ' + (budget ?? '待填') + ' 万元'
}

export function listDiagnosisRecords() {
  return request('/api/diagnosis-records')
}

export function readDiagnosisRecord(id) {
  return request('/api/diagnosis-records/' + encodeURIComponent(id))
}

export async function downloadGroupReport(payload) {
  const { filename, content } = await request('/api/group-report', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  const address = URL.createObjectURL(new Blob([content], { type: 'text/markdown;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = address
  link.download = filename
  document.body.append(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(address), 1000)
  return filename
}
