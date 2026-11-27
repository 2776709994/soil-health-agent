export const name = 'soil-live-chat'

export function apply(ctx) {
  ctx.on('agent/assistant-stream', ({ frame }) => {
    if (frame.type === 'start') {
      process.stdout.write(JSON.stringify({ type: 'live_start' }) + '\n')
      return
    }
    if (frame.type !== 'chunk') return
    const { chunk } = frame
    const type = chunk.type === 'reasoning-delta'
      ? 'thinking_delta'
      : chunk.type === 'text-delta' ? 'text_delta' : null
    if (type && chunk.text) {
      process.stdout.write(JSON.stringify({ type, text: chunk.text }) + '\n')
    }
  })
}
