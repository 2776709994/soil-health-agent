const { baselineSnapshot } = require('./group-calculator.js')

console.log(JSON.stringify(baselineSnapshot(process.argv[2])))
