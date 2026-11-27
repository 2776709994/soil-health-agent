const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

const source = fs.readFileSync(path.join(__dirname, '..', 'soil-agent.html'), 'utf8')
const script = source.match(/<script>([\s\S]*?)<\/script>/)
if (!script) throw new Error('未找到首页计算脚本。')
const moduleContext = { module: { exports: {} } }
vm.runInNewContext(script[1], moduleContext, { filename: 'soil-agent.html', timeout: 1000 })
if (typeof moduleContext.module.exports !== 'function') throw new Error('首页计算脚本没有导出情景快照。')
console.log(JSON.stringify(moduleContext.module.exports(process.argv[2])))
