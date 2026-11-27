// 原稿 soil-agent.html 的水盐模型使用学生模拟参数，供交互预览。
const AREA_M2_PER_MU = 666.67
const DEPTH_M = 0.2
const WATER_SALT_FACTOR = 0.64
const SOIL_SALT_FACTOR = 0.32

export function defaultWaterSaltSettings() {
  return {
    etMm: 550,
    plots: {
      S01: { target: 2.0, drainageEc: 12 },
      S02: { target: 2.2, drainageEc: 10 },
      S03: { target: 2.5, drainageEc: 10 },
      S04: { target: 3.0, drainageEc: 12 },
      S05: { target: 3.5, drainageEc: 12 },
    },
  }
}

function inRange(value, min, max = Infinity) {
  return Number.isFinite(value) && value >= min && value <= max
}

export function previewWaterSalt(draft, settings, waterCap) {
  const { ecw, ec_method: ecMethod, plots } = draft
  const { etMm } = settings
  const etWater = etMm / 1000 * AREA_M2_PER_MU
  const canModel = ecMethod === 'ECe_25C' && inRange(ecw, 0, 100)
    && inRange(etMm, 0) && inRange(waterCap, 0)

  const rows = plots.map(plot => {
    const soil = inRange(plot.bd, 0.8, 2) ? AREA_M2_PER_MU * DEPTH_M * plot.bd : null
    const salt = ecMethod === 'ECe_25C' && soil !== null && inRange(plot.ece, 0, 60)
      ? plot.ece * SOIL_SALT_FACTOR * soil : null
    const { target, drainageEc } = settings.plots[plot.id] ?? {}
    const row = { id: plot.id, area: plot.area_mu, soil, salt }
    if (!canModel || salt === null || !inRange(plot.area_mu, Number.EPSILON, 5000)
      || !inRange(target, Number.EPSILON, 60) || !inRange(drainageEc, 0, 100)) return row

    const lrDenominator = 5 * target - ecw
    const lr = lrDenominator > 0 ? ecw / lrDenominator : null
    const wm = lr === null ? null : lr * etWater
    const drainageDenominator = 2 * WATER_SALT_FACTOR * (drainageEc - ecw)
    const saltToRemove = (plot.ece - target) * SOIL_SALT_FACTOR * soil
    const wr = drainageDenominator > 0
      ? (saltToRemove + 2 * etWater * ecw * WATER_SALT_FACTOR) / drainageDenominator : null
    if (wm === null || wr === null) return { ...row, lr, wm, wr }

    const demand = Math.max(wm, wr)
    const water = Math.min(waterCap, demand)
    const net = water * drainageEc * WATER_SALT_FACTOR - (etWater + water) * ecw * WATER_SALT_FACTOR
    const eceAfterTwoYears = net <= 0 ? plot.ece : Math.max(target, plot.ece - 2 * net / (SOIL_SALT_FACTOR * soil))
    return {
      ...row, lr, wm, wr, water, net, eceAfterTwoYears,
      capped: demand > waterCap,
      reachesTarget: net > 0 && eceAfterTwoYears <= target + 1e-9,
    }
  })

  const calculated = rows.filter(row => row.water !== undefined)
  return {
    rows,
    calculatedCount: calculated.length,
    reachedCount: calculated.filter(row => row.reachesTarget).length,
    totalTwoYearWater: calculated.length
      ? calculated.reduce((total, row) => total + row.water * row.area * 2, 0) : null,
  }
}
