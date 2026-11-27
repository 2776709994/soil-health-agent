import './styles/workspace-theme.css'
import './styles/workspace-header.css'
import './styles/home-workspace.css'

const valueSelector = [
  '#kpiRow .v',
  '#waterTable tbody td:not(:first-child)',
  '#waterTable tfoot td',
  '#schemeGrid dd',
].join(', ')
let previous = []

function updateValues() {
  const next = []
  document.querySelectorAll(valueSelector).forEach((cell, index) => {
    const value = cell.textContent.trim()
    if (index < previous.length && previous[index] !== value) cell.classList.add('value-updated')
    next.push(value)
  })
  previous = next
}

updateValues()
document.addEventListener('soil-analysis-change', updateValues)
