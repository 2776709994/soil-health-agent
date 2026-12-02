const API_BASE = import.meta.env.VITE_API_BASE || ''

export async function request(path, options = {}) {
  let res
  try {
    res = await fetch(`${API_BASE}${path}`, options)
  } catch (err) {
    throw new Error(`无法连接工作台服务（${err.message || '网络错误'}）`)
  }
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    if (!data && (res.status === 504 || res.status === 524)) {
      throw new Error('模型响应超过网关时限（约 100 秒），本次未保存。请稍后重试。')
    }
    const detail = data && (data.detail || data.message)
    if (typeof detail === 'string' && detail) throw new Error(detail)
    if (Array.isArray(detail) && detail.length) {
      const first = detail[0]
      throw new Error(first?.msg ? `${first.msg}（${(first.loc || []).join('.')}）` : '请求参数不合法')
    }
    throw new Error(`请求失败（HTTP ${res.status}）`)
  }
  return data
}

export function fetchAnalysisDefaults() {
  return request('/api/analysis/defaults')
}

export function postAnalysis(inputs) {
  return request('/api/analysis', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(inputs),
  })
}
