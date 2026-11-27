/* 静态参考层：仅保留不随分析结果变化的资料与教学口径。
   所有数值结论（地块、路线、费用、资源、质控）来自 /api/analysis。 */
const REFERENCE_DATA = {
  meta: {
    caseTitle: '西北某灌区 · 200 亩玉米田',
    subtitle: '5 个地块 · 两年改良方案 · 教学模拟数据',
    years: 2,
  },

  sources: [
    {
      id: 'S-01', type: '标准', title: '农田灌溉水质标准',
      meta: 'GB 5084-2021（待核对）',
      scope: '灌溉水 ECw、盐分与水质',
      note: '用于 ECw 的背景判断；正式版需核对条款号与适用范围。',
      status: '待核对',
    },
    {
      id: 'S-02', type: '标准', title: '土壤检测方法（pH、ECe、有机质、CEC）',
      meta: 'NY/T 1121 系列（待核对）',
      scope: 'pH 1:2.5；ECe 25℃饱和糊状土',
      note: '方法口径必须与阈值一致；EC1:5 不能直接套 ECe 分级。',
      status: '待核对',
    },
    {
      id: 'S-03', type: '标准/官方', title: '盐渍化分级与改良技术资料',
      meta: '待核对版本',
      scope: '盐分分级、钠化判定',
      note: '阈值需逐条核对，不能直接用 AI 生成值。',
      status: '待核对',
    },
    {
      id: 'P-07', type: '论文', title: '生物炭/石膏改良盐碱土研究',
      meta: '待替换为正式文献（DOI）',
      scope: '材料用量、效果、适用条件',
      note: '示例占位；答辩前换成真实论文并核对数据。',
      status: '待替换',
    },
    {
      id: 'P-12', type: '论文', title: '秸秆炭化产率与还田效应',
      meta: '待替换',
      scope: '转化产率、碳氮比',
      note: '产率按干基 25–35% 计，需文献支撑。',
      status: '待替换',
    },
  ],

  monitoring: [
    { indicator: 'ECe、pH', frequency: '每年 2 次', points: '5 个地块', purpose: '盐分/碱度变化' },
    { indicator: 'ESP、SAR、CEC', frequency: '基线 + 第 2 年', points: '5 个地块', purpose: '钠化判定' },
    { indicator: '有机质、容重', frequency: '每年 1 次', points: '5 个地块', purpose: '结构与肥力' },
    { indicator: '出苗率、产量', frequency: '每季', points: '5 个地块', purpose: '现状与效果（描述性）' },
    { indicator: '排水、水位、排放水质', frequency: '每季', points: 'S04/S05 及排放口', purpose: '排水与盐分去向' },
    { indicator: '实际淋洗水量', frequency: '每次淋洗', points: '各地块', purpose: '与拟投水、上限核对' },
  ],

  testPlan: [
    { item: 'ESP、SAR、CEC', purpose: '判定钠化程度；决定是否施钙基材料', method: '乙酸铵交换法 / 饱和糊状土浸提（按标准核对）', priority: '高' },
    { item: '主要离子（Na⁺、Ca²⁺、Mg²⁺、Cl⁻、HCO₃⁻）', purpose: '评价钠害、氯害与灌溉水质', method: '土壤/水常规离子分析', priority: '中' },
    { item: '排水去向与水质', purpose: '判断淋洗是否可行、是否影响受纳水体', method: '现场调查 + 排水取样', priority: '高' },
    { item: '粪肥含水率、盐分、重金属、腐熟度', purpose: '材料品质与施用量', method: '按有机肥料/农用污泥相关标准核对', priority: '中' },
    { item: '出苗率、产量', purpose: '现状描述与后续效果监测', method: '田间调查；不作为措施效果证明', priority: '低' },
  ],
}

export default REFERENCE_DATA
