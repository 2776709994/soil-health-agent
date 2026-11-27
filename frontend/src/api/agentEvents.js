export async function readAgentEvents(response, onEvent) {
  if (!response.body) throw new Error('当前浏览器不支持流式响应。')
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  function deliver(block) {
    const data = block.split(/\r?\n/)
      .filter(line => line.startsWith('data:'))
      .map(line => line.slice(5).trimStart())
      .join('\n')
    if (!data) return
    let event
    try { event = JSON.parse(data) } catch { return }
    onEvent(event)
  }

  try {
    while (true) {
      const { value, done } = await reader.read()
      buffer += decoder.decode(value, { stream: !done })
      const blocks = buffer.split(/\r?\n\r?\n/)
      buffer = blocks.pop()
      for (const block of blocks) deliver(block)
      if (done) {
        deliver(buffer)
        break
      }
    }
  } finally {
    reader.releaseLock()
  }
}
