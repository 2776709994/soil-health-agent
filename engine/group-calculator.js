// Shared by the Vue dashboard, the standalone page and the server baseline.
(function(){
  'use strict';

  var K = 0.64;          // EC→TDS，g/L per dS/m
  var SALT = 0.32;       // 盐分换算，g/kg per dS/m
  var HA_MU = 15;        // 1 公顷 = 15 亩
  var CURRENT_DRAIN_EC = {'较好':12, '一般':10, '较差':8};

  var DEFAULT_PLOTS = [
    {id:'S01', area:40, pH:8.5, ECe:2.1, OM:15, BD:1.35, germ:82, drain:'较好', CEC:12, ESP:6,  SAR:4,  target:2.0, ECd:12},
    {id:'S02', area:40, pH:8.8, ECe:3.2, OM:12, BD:1.42, germ:72, drain:'一般', CEC:13, ESP:12, SAR:7,  target:2.2, ECd:10},
    {id:'S03', area:40, pH:9.0, ECe:4.0, OM:10, BD:1.48, germ:61, drain:'一般', CEC:14, ESP:20, SAR:12, target:2.5, ECd:10},
    {id:'S04', area:40, pH:9.3, ECe:5.0, OM:8,  BD:1.54, germ:48, drain:'较差', CEC:15, ESP:30, SAR:18, target:3.0, ECd:12},
    {id:'S05', area:40, pH:9.5, ECe:5.8, OM:6,  BD:1.60, germ:36, drain:'较差', CEC:16, ESP:40, SAR:25, target:3.5, ECd:12}
  ];

  var DEFAULT_PARAMS = {
    waterCap:40, budget:60, ET:550, ECw:0.8,
    gypsumPrice:260, organicPrice:620,
    straw:80, manure:100, purchased:200,
    ecMethod:'saturated',     // saturated | unknown
    gypsumPure:0.85,
    transportRate:1.2,
    laborRate:52,
    compostYield:0.5
  };

  function clone(value){ return JSON.parse(JSON.stringify(value)); }

  function createDraft(){
    return {mode:'scenario', plots:clone(DEFAULT_PLOTS), params:clone(DEFAULT_PARAMS), selected:'S05', monitoring:null};
  }

  /* ================= 计算核心 ================= */
  var PLOT_CHECKS = {
    area:['面积（亩）',0.01,Infinity], pH:['pH',3,11], ECe:['ECe（dS/m）',0,50],
    OM:['有机质（g/kg）',0,100], BD:['容重（g/cm³）',0.8,1.9], germ:['出苗率（%）',0,100]
  };
  var SCENARIO_CHECKS = {
    CEC:['CEC（cmol/kg）',0,Infinity], ESP:['ESP（%）',0,100], SAR:['SAR',0,Infinity],
    target:['目标 ECe（dS/m）',0,50], ECd:['排盐浓度（dS/m）',0,Infinity]
  };
  var FIELD_CHECKS = {
    waterCap:['用水上限',0,Infinity], budget:['预算',0,Infinity],
    ECw:['灌溉水 ECw',0,Infinity], straw:['秸秆供应量',0,Infinity], manure:['粪肥供应量',0,Infinity]
  };
  var SIMULATION_CHECKS = {
    ET:['玉米季 ET',0,Infinity], gypsumPrice:['石膏单价',0,Infinity],
    organicPrice:['有机肥单价',0,Infinity], purchased:['外购有机肥量',0,Infinity],
    gypsumPure:['石膏纯度',0.001,1], transportRate:['运输单价',0,Infinity],
    laborRate:['人工单价',0,Infinity], compostYield:['堆肥得率',0,1]
  };

  function checkInputs(s){
    var checks = [];
    function checkFields(data, bounds, plotId){
      var label = plotId ? plotId+' ' : '';
      Object.keys(bounds).forEach(function(key){
        var rule = bounds[key], value = data[key];
        if (!Number.isFinite(value) || value < rule[1] || value > rule[2]) {
          var range = rule[2] === Infinity ? '不小于 '+rule[1] : '在 '+rule[1]+'–'+rule[2]+' 内';
          checks.push({level:'bad', plotId:plotId, field:key, text:label+rule[0]+' 缺失或无效，请填写'+range+'的数值。'});
        } else if (value > Number.MAX_SAFE_INTEGER) {
          checks.push({level:'bad', plotId:plotId, field:key, text:label+rule[0]+' 超出可计算的数值范围。'});
        }
      });
    }
    checkFields(s.params, FIELD_CHECKS, '');
    if (s.mode === 'scenario') checkFields(s.params, SIMULATION_CHECKS, '');
    if (s.params.ecMethod !== 'saturated') {
      checks.push({level:'bad', field:'ecMethod', text:'EC 测定方法未确认，暂停盐分分级与水盐核算，其他指标仍可诊断。'});
    }
    s.plots.forEach(function(pl){
      checkFields(pl, PLOT_CHECKS, pl.id);
      if (s.mode === 'scenario') {
        var scenarioFields = {...SCENARIO_CHECKS};
        ['ESP','SAR','CEC'].forEach(function(key){
          if (pl[key] == null) {
            delete scenarioFields[key];
            checks.push({level:'info', plotId:pl.id, field:key, text:pl.id+' 缺少 '+key+'，暂无法核算精确石膏量。'});
          }
        });
        checkFields(pl, scenarioFields, pl.id);
      }
      if (!Object.hasOwn(CURRENT_DRAIN_EC, pl.drain)) {
        checks.push({level:'bad', plotId:pl.id, field:'drain', text:pl.id+' 排水等级缺失或无效。'});
      }
    });
    return checks;
  }

  function diagnose(pl, halted, fields){
    var valid = !fields.some(function(key){ return key in PLOT_CHECKS || key === 'drain'; });
    var ecKnown = valid && !halted.salinity;
    var missingSodicity = ['ESP','SAR','CEC'].filter(function(key){ return halted.strict || pl[key] == null || fields.includes(key); });
    var limitedGypsum = !valid || missingSodicity.length > 0 || halted.gypsumInput;
    var esp = limitedGypsum ? null : pl.ESP;
    var salLevel = !ecKnown ? null : pl.ECe < 2 ? 0 : pl.ECe < 4 ? 1 : pl.ECe < 8 ? 2 : 3;
    var alkaliLevel = esp === null ? null : esp > 30 ? 3 : esp > 15 ? 2 : esp > 10 ? 1 : 0;
    return {
      id:pl.id, area:pl.area, pH:pl.pH, ECe:pl.ECe, OM:pl.OM, BD:pl.BD,
      germ:pl.germ, drain:pl.drain,
      target:halted.strict ? null : pl.target, ECd:halted.strict ? null : pl.ECd,
      yr:ecKnown ? Math.max(0, Math.min(100, 100 - 12 * (pl.ECe - 1.7))) : null,
      salLevel:salLevel, salClass:ecKnown ? ['非盐化','轻度','中度','重度'][salLevel] : '暂不可判',
      esp:esp, cec:limitedGypsum ? null : pl.CEC, sar:limitedGypsum ? null : pl.SAR,
      alkaliLevel:alkaliLevel, alkali:!valid?'待质控':esp===null?'疑似碱性障碍':['非碱化','轻度','中度','重度'][alkaliLevel],
      structLevel:!valid ? null : pl.BD > 1.5 ? 2 : pl.BD > 1.4 ? 1 : 0,
      fertLevel:!valid ? null : pl.OM >= 20 ? 0 : pl.OM >= 15 ? 1 : pl.OM >= 10 ? 2 : 3,
      evidence:!valid?'D 待质控':(ecKnown?'盐分 A':'盐分 D（方法待确认）')+' · 结构/肥力 B · 钠化/排水 C',
      evidenceGrades:valid?{salinity:ecKnown?'A':'D', sodicity:'C', structure:'B', fertility:'B', drainage:'C'}:{salinity:'D', sodicity:'D', structure:'D', fertility:'D', drainage:'D'},
      missing:!valid?[]:missingSodicity.concat(['主要离子','地下水埋深','排水去向与水质','材料品质']),
      qcBlocked:!valid, waterInputBlocked:fields.includes('target') || fields.includes('ECd'), limitedGypsum:limitedGypsum,
      gypsumRange:valid && limitedGypsum ? [0,86 * 18 * (45 - 10) * pl.BD * 0.2 / 1000 * pl.area / HA_MU / 0.85] : null,
      eceSource:pl.monitoringEce ? '第二年监测实测' : pl.ECe === DEFAULT_PLOTS.find(function(base){return base.id===pl.id;})?.ECe ? '教师给定' : '情景录入'
    };
  }

  function applyRules(row, halted){
    var limits = [];
    if (!row.qcBlocked) {
      // R13 先处理数据口径，再按排水、盐分、碱化、结构、肥力的顺序处理冲突。
      if (row.drain === '较差') limits.push({name:'排水', main:true});
      if (row.salLevel >= 1) limits.push({name:row.salLevel === 1 ? '轻度盐分' : '盐分', main:true});
      if (row.alkaliLevel >= 1) limits.push({name:row.alkaliLevel === 1 ? '碱化风险' : '碱化', main:row.alkaliLevel >= 2});
      if (row.structLevel > 0) limits.push({name:'结构', main:row.structLevel === 2});
      if (row.fertLevel > 0) limits.push({name:row.fertLevel === 1 ? '肥力维持' : '肥力', main:row.fertLevel === 3});
    }
    var mainCount = limits.length > 1 && limits[1].main ? 2 : 1;
    row.main = limits.length ? limits.slice(0, mainCount).map(function(item){ return item.name; }) : [row.qcBlocked ? '待质控' : '维持现状'];
    row.sub = limits.slice(mainCount, mainCount + 2).map(function(item){ return item.name; });
    row.ruleIds = row.qcBlocked ? ['R02'] : halted.salinity ? ['R13'] : ['R03','R13'];
    if (halted.salinity) row.ruleIds.push('R04');
    if (!row.qcBlocked && row.limitedGypsum) row.ruleIds.push('R05');
    if (!row.qcBlocked && row.drain === '较差') row.ruleIds.push('R06');
    if (!row.qcBlocked && (row.structLevel > 0 || row.OM < 10)) row.ruleIds.push('R07');
  }

  function waterBalance(r, p, ecD, paused){
    var result = {lr:null, wm:null, wr:null, w:null, net:null, ece2:null, reach:false, waterNeeded:null, waterMeetsNeed:null, designReached:null};
    if (paused) return result;
    var lrDenom = 5 * r.target - p.ECw;
    var saltDenom = 2 * K * (ecD - p.ECw);
    var demand = p.ET / 1000 * 666.67;
    if (lrDenom > 0) {
      result.lr = p.ECw / lrDenom;
      result.wm = result.lr * demand;
      if (!Number.isFinite(result.wm)) result.lr = result.wm = null;
    }
    if (saltDenom > 0) {
      result.wr = ((r.ECe - r.target) * SALT * r.soil + 2 * demand * p.ECw * K) / saltDenom;
      if (!Number.isFinite(result.wr)) result.wr = null;
    }
    if (result.wm === null || result.wr === null) return result;
    result.waterNeeded = Math.max(result.wm, result.wr);
    result.w = Math.min(p.waterCap, result.waterNeeded);
    result.waterMeetsNeed = result.waterNeeded <= p.waterCap + 1e-9;
    result.capped = !result.waterMeetsNeed;
    result.net = result.w * ecD * K - (demand + result.w) * p.ECw * K;
    result.ece2 = result.net <= 0 ? r.ECe : Math.max(r.target, r.ECe - 2 * result.net / (SALT * r.soil));
    result.reach = result.ece2 <= r.target + 1e-9;
    result.designReached = result.reach && result.waterMeetsNeed;
    return result;
  }

  function costLine(name, quantity, unit, unitPrice){
    return {name:name, quantity:quantity, unit:unit, amount:quantity * unitPrice};
  }

  function compute(draft){
    // 读取独立的情景副本，改参或复算都不写回教师给定基准。
    var s = clone(draft), p = s.params, strict = s.mode === 'strict';
    var qc = checkInputs(s);
    var badGlobal = new Set(qc.filter(function(item){return item.level==='bad' && !item.plotId;}).map(function(item){return item.field;}));
    var needs = function(fields){ return fields.some(function(field){ return badGlobal.has(field); }); };
    var halted = {
      salinity:badGlobal.has('ecMethod'), strict:strict,
      water:strict || needs(['ecMethod','ECw','ET','waterCap']),
      gypsumInput:badGlobal.has('gypsumPure'), budget:badGlobal.has('budget'),
      organic:strict || needs(['straw','manure','purchased','compostYield']),
      costs:needs(['transportRate','laborRate']),
      gypsumPrice:badGlobal.has('gypsumPrice'), organicPrice:badGlobal.has('organicPrice')
    };
    var out = {qc:qc, halted:halted, plots:[]};
    out.plots = s.plots.map(function(pl){
      return diagnose(pl, halted, qc.filter(function(item){return item.level==='bad' && item.plotId===pl.id;}).map(function(item){return item.field;}));
    });
    halted.input = out.plots.every(function(row){ return row.qcBlocked; });
    halted.diagnosis = halted.input;
    halted.partial = qc.some(function(item){ return item.level==='bad'; });
    halted.gypsum = out.plots.some(function(row){ return row.limitedGypsum; });
    var diagnosisStatus = halted.diagnosis ? 'blocked' : halted.partial || halted.gypsum ? 'limited' : 'done';
    out.workflow = [
      {id:'read', label:'输入与来源登记', status:'done'},
      {id:'qc', label:'数据质控', status:halted.input?'blocked':halted.partial?'limited':'done'},
      {id:'diagnosis', label:'多维土壤诊断', status:diagnosisStatus}
    ];
    out.plots.forEach(function(row){ applyRules(row, halted); });
    out.candidates = candidateRoutes(out.plots);
    out.workflow.push({id:'candidates', label:'初选改良路线', status:diagnosisStatus});
    out.plots.forEach(function(row){
      row.soil = row.qcBlocked ? null : 666.67 * 0.2 * row.BD;
      row.salt = halted.salinity || row.qcBlocked ? null : row.ECe * SALT * row.soil;
      Object.assign(row, waterBalance(row, p, row.ECd, halted.water || row.qcBlocked || row.waterInputBlocked));
      if (row.waterMeetsNeed === false) row.ruleIds.push('R10');
      if (!halted.water && !row.qcBlocked && !row.waterInputBlocked && row.waterNeeded === null) {
        qc.push({level:'info', text:row.id+' 的淋洗需水待核算，请核对目标 ECe、灌溉水 ECw 和有效排盐浓度。'});
      }

      row.grHa = row.limitedGypsum ? null : 86 * row.cec * Math.max(0, row.esp - 10) * row.BD * 0.2 / 1000;
      row.gypsumPure = row.grHa === null ? null : row.grHa * (row.area / HA_MU);
      row.gypsumProduct = row.gypsumPure === null ? null : row.gypsumPure / p.gypsumPure;
      row.organic = strict || row.qcBlocked ? null : Math.round((row.area / 40) * (row.fertLevel >= 3 ? 65 : row.fertLevel === 2 ? 55 : 50));
    });
    var waterComplete = out.plots.every(function(row){ return row.waterMeetsNeed !== null; });
    halted.cost = !waterComplete || halted.gypsum || halted.organic || halted.costs || halted.gypsumPrice || halted.organicPrice;
    var calcStatus = halted.diagnosis ? 'blocked' : halted.cost ? 'limited' : 'done';
    out.workflow.push({id:'calculation', label:'定量核算', status:calcStatus});

    // --- 汇总 ---
    var tot = {water:0, gypsumPure:0, gypsumProduct:0, organic:0};
    out.plots.forEach(function(r){
      if (r.w !== null) tot.water += r.w * r.area * 2;
      if (r.gypsumPure !== null) { tot.gypsumPure += r.gypsumPure; tot.gypsumProduct += r.gypsumProduct; }
      tot.organic += r.organic;
    });

    var compost = null, compostWet = null, biocharDry = null, organicTotal = null, organicShortfall = null, omIncrease = null;
    if (!halted.organic && !halted.diagnosis) {
      compost = (p.straw + p.manure) * p.compostYield;
      compostWet = compost / 0.65;
      biocharDry = p.straw * 0.30;
      organicTotal = compost + p.purchased;
      organicShortfall = out.plots.some(function(row){return row.qcBlocked;}) ? null : Math.max(0, tot.organic - organicTotal);
      // V3.0 §7：堆肥按干基，外购有机肥折干后计算有机质，土重沿用报告的 180 t/亩。
      var totalArea = out.plots.reduce(function(sum, row){ return sum + row.area; }, 0);
      var organicMatter = compost * 0.50 + p.purchased * 0.70 * 0.45;
      omIncrease = organicShortfall === null ? null : organicMatter * 0.30 * 1000 / (totalArea * 180);
    }
    var fieldArea = out.plots.reduce(function(sum, row){ return sum + (row.qcBlocked ? 0 : row.area); }, 0);
    var poorDrainArea = out.plots.reduce(function(sum, row){ return sum + (!row.qcBlocked && row.drain === '较差' ? row.area : 0); }, 0);
    var engineering = {area:fieldArea, drainage:poorDrainArea, monitoring:out.plots.length * 6};
    var cost = {}, costLines = [], sub = null, reserve = null;
    if (!halted.cost) {
      costLines = [
        costLine('石膏（产品）', tot.gypsumProduct, 't', p.gypsumPrice + 30 * p.transportRate),
        costLine('秸秆收集', p.straw, 't', 120),
        costLine('粪肥', p.manure, 't', 250),
        costLine('原料运输', p.straw * 10 + p.manure * 15, 't·km', p.transportRate),
        costLine('堆制', compost, 't（干基）', 120),
        costLine('外购有机肥', p.purchased, 't', p.organicPrice),
        costLine('施用人工', tot.gypsumProduct + organicTotal, 't', p.laborRate),
        costLine('暗管排水', engineering.drainage, '亩', 1200),
        costLine('深松', 120, '亩', 60),
        costLine('耐盐品种', engineering.area, '亩', 45),
        costLine('覆盖', engineering.drainage, '亩', 60),
        costLine('监测', engineering.monitoring, '样次', 350),
        costLine('水费', tot.water, 'm³', 0.4)
      ];
      costLines.forEach(function(line){ cost[line.name] = line.amount; });
      sub = Object.values(cost).reduce(function(sum, value){ return sum + value; }, 0);
      reserve = sub * 0.10;
    }
    out.totals = {
      water:waterComplete ? tot.water : null,
      gypsumPure:halted.gypsum ? null : tot.gypsumPure,
      gypsumProduct:halted.gypsum ? null : tot.gypsumProduct,
      organic:organicTotal, compost:compost, compostWet:compostWet, biocharDry:biocharDry,
      organicShortfall:organicShortfall, omIncrease:omIncrease,
      cost:cost, costLines:costLines, costSub:sub, reserve:reserve, costTotal:halted.cost ? null : sub + reserve,
      budget:halted.budget ? null : p.budget * 10000, balance:halted.cost || halted.budget ? null : p.budget * 10000 - (sub + reserve),
      reached:waterComplete ? out.plots.filter(function(r){ return r.reach; }).length : null,
      waterSatisfied:waterComplete ? out.plots.filter(function(r){ return r.waterMeetsNeed; }).length : null,
      designReached:waterComplete ? out.plots.filter(function(r){ return r.designReached; }).length : null,
      total: out.plots.length
    };

    // --- 四条路线 ---
    out.schemes = buildSchemes(s, out, engineering);
    out.checkpoints = checkpoints(out);
    out.workflow.push(
      {id:'routes', label:'工程约束与路线迭代', status:halted.diagnosis?'blocked':out.checkpoints.d3.status==='passed'?'done':'limited'},
      {id:'output', label:'分地块方案与两年计划', status:out.checkpoints.d3.status==='passed'?'done':'limited'},
      {id:'monitoring', label:'监测反馈、重算与归档', status:s.monitoring?'done':'limited'}
    );
    out.plots.forEach(function(row){ row.ruleIds.push('R14'); });
    var rules = new Set(out.plots.flatMap(function(row){ return row.ruleIds; }));
    if (organicTotal !== null) { rules.add('R08'); rules.add('R12'); }
    if (organicShortfall > 0) rules.add('R09');
    if (out.totals.budget !== null && out.schemes.some(function(route){ return route.cost > out.totals.budget; })) rules.add('R11');
    out.ruleLog = Array.from(rules).sort();
    return out;
  }

  function checkpoints(out){
    var h = out.halted, totals = out.totals;
    var d1 = h.diagnosis
      ? {status:'blocked', detail:h.input?'补录或修正异常值后重新质控。':'先核实 EC 测定方法与单位，再进入诊断。'}
      : h.partial ? {status:'limited',detail:'已暂停受异常输入影响的地块或计算，合格数据继续处理。'}
      : {status:'passed', detail:'基础输入通过。教师未提供的项目已列为待测。'};
    var missing = out.plots.filter(function(row){ return !row.qcBlocked && row.limitedGypsum; }).map(function(row){ return row.id; });
    var d2 = h.diagnosis ? {status:'blocked', detail:'等待质控。'} : missing.length
      ? {status:'limited', detail:missing.join('、')+' 的钠化或石膏参数待确认。石膏仅展示带假设的区间。'}
      : out.plots.some(function(row){return row.qcBlocked;}) ? {status:'limited', detail:'已核对通过输入质控的地块。'}
      : {status:'passed', detail:'本次情景参数齐全。钠化及石膏估算采用学生模拟值。'};
    var ready = out.schemes.filter(function(route){
      return totals.budget !== null && route.designReached === route.total && route.cost !== null && route.cost <= totals.budget && route.organicShortfall === 0;
    });
    var d3 = {status:'blocked', detail:'当前无路线通过完整约束核对。可调整目标、分期、外购或改路线，再重算。'};
    if (h.diagnosis) d3.detail = '等待质控和核算。';
    else if (h.strict) d3 = {status:'limited', detail:'需补齐水盐、材料及价格参数后再核对约束。'};
    else if (ready.length) d3 = {status:'passed', detail:'通过模拟约束核对的路线为 '+ready.map(function(route){ return route.key; }).join('、')+'。落实排水和材料条件后再实施。'};
    else if (h.partial) d3 = {status:'limited', detail:'部分必要输入尚未通过质控，全场工程约束待核对。'};
    return {d1:d1, d2:d2, d3:d3};
  }

  function candidateRoutes(plots){
    var valid = plots.filter(function(row){return !row.qcBlocked;});
    var drainage = valid.filter(function(row){return row.drain==='较差';}).map(function(row){return row.id;});
    var fertility = valid.filter(function(row){return row.fertLevel>=2;}).map(function(row){return row.id;});
    var sodicity = valid.filter(function(row){return row.alkaliLevel>=2;}).length;
    var scores = {A:sodicity, B:fertility.length, C:drainage.length*2, D:fertility.length+sodicity+drainage.length*2};
    return [
      {key:'A', name:'A 化学主导', desc:'石膏调理与淋洗', gypsum:true, organic:false, drainage:false, reason:'适用于有钠化证据的地块，需先核实排水和石膏质量。'},
      {key:'B', name:'B 有机主导', desc:'有机物料、深松与淋洗', gypsum:false, organic:true, drainage:false, reason:(fertility.length?fertility.join('、')+' 肥力偏低。':'适用于培肥及结构改善。')+' 需落实物料供应。'},
      {key:'C', name:'C 排水主导', desc:'暗管排水、淋洗与耐盐品种', gypsum:false, organic:false, drainage:true, reason:(drainage.length?drainage.join('、')+' 排水较差，应先核实排水出路。':'适用于需增强排盐能力的地块。')},
      {key:'D', name:'D 综合', desc:'按地块组合排水、调理与培肥', gypsum:true, organic:true, drainage:true, rec:true, reason:'适用于多个限制叠加的情景，需同时核对工程和资源约束。'}
    ].sort(function(a,b){return scores[b.key]-scores[a.key];});
  }

  function buildSchemes(s, out, engineering){
    var p = s.params, h = out.halted;
    var strict = s.mode === 'strict';
    var list = out.candidates.slice().sort(function(a,b){return a.key.localeCompare(b.key);});

    return list.map(function(sc){
      var reached = 0, water = 0, gypsumProd = 0, waterSatisfied = 0, designReached = 0;
      var waterUnavailable = out.halted.water;
      out.plots.forEach(function(r){
        var ecD = sc.drainage ? r.ECd : CURRENT_DRAIN_EC[r.drain];
        if (sc.gypsum && r.gypsumProduct !== null) gypsumProd += r.gypsumProduct;
        var balance = waterBalance(r, p, ecD, h.water || r.qcBlocked || r.waterInputBlocked);
        if (balance.waterMeetsNeed === null) {
          waterUnavailable = true;
          return;
        }
        if (balance.reach) reached++;
        if (balance.waterMeetsNeed) waterSatisfied++;
        if (balance.designReached) designReached++;
        water += balance.w * r.area * 2;
      });

      var cost = null;
      if (!waterUnavailable && !h.costs && !(sc.gypsum && (h.gypsum || h.gypsumPrice)) && !(sc.organic && (h.organic || h.organicPrice))) {
        cost = engineering.monitoring * 350 + water * 0.4;
        if (sc.gypsum) cost += gypsumProd * (p.gypsumPrice + 30 * p.transportRate + p.laborRate);
        if (sc.organic) {
          cost += p.straw * 120 + p.manure * 250 + (p.straw * 10 + p.manure * 15) * p.transportRate
            + out.totals.compost * 120 + p.purchased * p.organicPrice + 120 * 60 + out.totals.organic * p.laborRate;
        }
        if (sc.drainage) cost += engineering.drainage * (1200 + 60) + engineering.area * 45;
        cost *= 1.10;
      }

      return {
        key:sc.key, name:sc.name, desc:sc.desc, rec:!!sc.rec,
        reached:waterUnavailable ? null : reached, total:out.plots.length,
        waterSatisfied:waterUnavailable ? null : waterSatisfied,
        designReached:waterUnavailable ? null : designReached,
        organicShortfall:sc.organic ? out.totals.organicShortfall : 0,
        water:waterUnavailable ? null : water, cost:cost,
        esp: strict || out.halted.gypsum ? '待补测' : sc.gypsum ? '需按排水和补测结果验证' : '未安排钠化调理',
        risk: sc.key === 'A' ? '无排水时钠排不出，效果不可持续'
          : sc.key === 'B' ? '盐分、碱化未解决'
          : sc.key === 'C' ? '碱化与结构未解决，返盐风险'
          : '依赖排水工程与材料品质'
      };
    });
  }

  function runChecks(){
    var results = [];

    // T1 基础地块
    (function(){
      var s = {mode:'scenario', plots:clone(DEFAULT_PLOTS), params:clone(DEFAULT_PARAMS)};
      var r = compute(s);
      var waters = r.plots.map(function(x){ return x.w; });
      var pass = r.totals.designReached === 5 && r.checkpoints.d3.status === 'passed'
        && Math.abs(r.totals.gypsumProduct - 79.5) < 0.6
        && Math.abs(r.totals.costTotal/10000 - 38.3) < 0.15;
      results.push({id:'T1', name:'基础地块', pass:pass,
        expect:'5/5 达标；水 31.9–39.9；石膏 79.5 t；费用 38.3 万',
        actual:'达标 ' + r.totals.reached + '/5；水 ' + Math.min.apply(null, waters).toFixed(1) + '–' + Math.max.apply(null, waters).toFixed(1)
          + '；石膏 ' + r.totals.gypsumProduct.toFixed(1) + ' t；' + (r.totals.costTotal/10000).toFixed(1) + ' 万'});
    })();

    // T2 相同 ECe 不同排水
    (function(){
      var plots = clone(DEFAULT_PLOTS);
      plots[2] = {id:'S03', area:40, pH:9.0, ECe:4.0, OM:10, BD:1.48, germ:61, drain:'一般', CEC:14, ESP:20, SAR:12, target:2.5, ECd:10};
      var extra = {id:'S03b', area:40, pH:9.0, ECe:4.0, OM:10, BD:1.48, germ:61, drain:'较差', CEC:14, ESP:20, SAR:12, target:2.5, ECd:8};
      plots.push(extra);
      var params = clone(DEFAULT_PARAMS);
      var r = compute({mode:'scenario', plots:plots, params:params});
      var a = r.plots[2];
      params.waterCap = 30;
      var b = compute({mode:'scenario', plots:[extra], params:params}).plots[0];
      var pass = Math.abs(a.w - 39.9) < 0.05 && a.designReached && !b.reach
        && b.w === 30 && Math.abs(b.net + 49.5) < 0.1 && b.ece2 === 4 && b.main[0] === '排水';
      results.push({id:'T2', name:'相同 ECe、不同排水', pass:pass,
        expect:'S03 在 40 上限下用水 39.9，ECe 到 2.50；S03b 在 30 上限下净排盐约 −49.5，ECe 仍 4.00',
        actual:'S03 W=' + a.w.toFixed(1) + ' → ' + a.ece2.toFixed(2) + (a.reach?' 达标':' 未达')
          + '；S03b W=' + b.w.toFixed(1) + ' 净排盐=' + (b.net===null?'—':b.net.toFixed(1)) + ' → ' + b.ece2.toFixed(2)});
    })();

    // T3 EC 方法缺失
    (function(){
      var params = clone(DEFAULT_PARAMS); params.ecMethod = 'unknown';
      var r = compute({mode:'scenario', plots:clone(DEFAULT_PLOTS), params:params});
      var allNull = r.checkpoints.d1.status === 'limited' && r.plots.every(function(x){ return x.lr === null && x.w === null && x.salLevel === null && x.yr === null; });
      results.push({id:'T3', name:'EC 测定方法缺失', pass:allNull,
        expect:'盐分模块停摆，全部地块 LR 为空，不判等级、不算淋洗',
        actual: allNull ? '全部地块 LR 为空，盐分模块停摆' : '仍有地块输出了 LR'});
    })();

    // T4 ESP/CEC 缺失却要精确石膏量
    (function(){
      var r = compute({mode:'strict', plots:clone(DEFAULT_PLOTS), params:clone(DEFAULT_PARAMS)});
      var noGypsum = r.checkpoints.d2.status === 'limited' && r.plots.every(function(x){ return x.gypsumProduct === null && x.alkaliLevel === null && x.gypsumRange !== null; });
      results.push({id:'T4', name:'ESP/CEC 缺失却要精确石膏量', pass:noGypsum,
        expect:'严格模式停算石膏，列出 ESP、SAR、CEC 补测项',
        actual:noGypsum ? '全部地块钠化待测，石膏产品量留空' : '仍给出了单值或钠化等级'});
    })();

    // T5 原料供应不足
    (function(){
      var draft = createDraft();
      draft.params.purchased = 0;
      var before = compute(draft);
      draft.params.purchased = before.totals.organicShortfall;
      var after = compute(draft);
      var buyCost = after.totals.cost['外购有机肥'];
      var pass = before.totals.compost === 90 && before.totals.organicShortfall === 200
        && before.schemes.find(function(route){ return route.key === 'D'; }).organicShortfall === 200
        && after.totals.organicShortfall === 0 && buyCost === 124000;
      results.push({id:'T5', name:'原料供应不足', pass:pass,
        expect:'按五块地的模拟用量需求为 290 t。堆肥 90 t，需外购 200 t，费用 12.4 万元',
        actual:'堆肥 ' + before.totals.compost + ' t，缺口 ' + before.totals.organicShortfall
          + ' t，外购 ' + (buyCost/10000).toFixed(1) + ' 万元，剩余缺口 ' + after.totals.organicShortfall + ' t'});
    })();

    // T6 供水上限 -25%
    (function(){
      var params = clone(DEFAULT_PARAMS); params.waterCap = 30;
      var r = compute({mode:'scenario', plots:clone(DEFAULT_PLOTS), params:params});
      var s02 = r.plots[1], s03 = r.plots[2], s04 = r.plots[3], s05 = r.plots[4];
      var pass = r.totals.reached === 1 && r.totals.designReached === 0 && r.checkpoints.d3.status === 'blocked' && s04.ece2.toFixed(2) === '4.17' && s05.ece2.toFixed(2) === '5.00';
      results.push({id:'T6', name:'供水上限 −25%', pass:pass,
        expect:'水盐设计达标 0/5；预测 ECe 到线 1/5；S04/S05 降至 4.17/5.00',
        actual:'设计达标 ' + r.totals.designReached + '/5；预测到线 ' + r.totals.reached + '/5；S02→' + s02.ece2.toFixed(2) + '；S03→' + s03.ece2.toFixed(2)
          + '；S04→' + s04.ece2.toFixed(2) + '；S05→' + s05.ece2.toFixed(2)});
    })();

    return results;
  }

  function scenarioSnapshot(s, res){
    var t = res.totals;
    return {
      mode: s.mode,
      selectedPlot: s.plots.some(function(row){return row.id===s.selected;}) ? s.selected : undefined,
      params: clone(s.params),
      plots: res.plots.map(function(r){
        return {
          id:r.id, area:r.area, pH:r.pH, ECe:r.ECe, target:r.target, drain:r.drain,
          OM:r.OM, BD:r.BD, germ:r.germ, esp:r.esp, cec:r.cec, ECd:r.ECd,
          sar:r.sar, qcBlocked:r.qcBlocked, evidence:r.evidence, evidenceGrades:r.evidenceGrades, missing:r.missing, eceSource:r.eceSource,
          main:r.main, sub:r.sub, ruleIds:r.ruleIds, salClass:r.salClass, yr:r.yr, alkali:r.alkali,
          lr:r.lr, wm:r.wm, wr:r.wr, w:r.w, net:r.net, waterNeeded:r.waterNeeded, waterMeetsNeed:r.waterMeetsNeed,
          ece2:r.ece2, reached:r.ece2 === null ? null : r.reach, designReached:r.designReached,
          gypsumProduct:r.gypsumProduct, gypsumRange:r.gypsumRange, organic:r.organic
        };
      }),
      candidates: (res.halted.diagnosis?[]:res.candidates).map(function(route){return {key:route.key, reason:route.reason};}),
      schemes: res.schemes.map(function(r){
        return {key:r.key, reached:r.reached, total:r.total, water:r.water, cost:r.cost,
          waterSatisfied:r.waterSatisfied, designReached:r.designReached, organicShortfall:r.organicShortfall};
      }),
      totals: {
        water:t.water, reached:t.reached, waterSatisfied:t.waterSatisfied, designReached:t.designReached, costTotal:t.costTotal, balance:t.balance,
        gypsumProduct:t.gypsumProduct, organic:t.organic, compost:t.compost, compostWet:t.compostWet,
        biocharDry:t.biocharDry, organicShortfall:t.organicShortfall,
        omIncrease:t.omIncrease, cost:t.cost, reserve:t.reserve, costLines:t.costLines
      },
      halted: res.halted,
      qc: res.qc,
      workflow: res.workflow,
      ruleLog: res.ruleLog,
      checkpoints: res.checkpoints,
      monitoring: s.monitoring || undefined
    };
  }

  function restoreDraft(draft){
    var state = createDraft();
    if (!draft || !['strict','scenario'].includes(draft.mode) ||
        !Array.isArray(draft.plots) || draft.plots.length !== DEFAULT_PLOTS.length) return state;
    function restoreFields(defaults, values){
      var result = clone(defaults);
      Object.keys(defaults).forEach(function(key){
        var value = values && values[key];
        if (typeof defaults[key] === 'number' && (Number.isFinite(value) || value === null)) result[key] = value;
        if (key === 'ecMethod' && ['saturated','unknown'].indexOf(value) >= 0) result[key] = value;
        if (key === 'drain' && ['较好','一般','较差'].indexOf(value) >= 0) result[key] = value;
      });
      return result;
    }
    state.mode = draft.mode;
    state.params = restoreFields(DEFAULT_PARAMS, draft.params);
    state.plots = DEFAULT_PLOTS.map(function(pl,i){
      var row = restoreFields(pl, draft.plots[i]);
      if (draft.plots[i]?.monitoringEce === true) row.monitoringEce = true;
      return row;
    });
    var monitoring = draft.monitoring;
    if (monitoring && state.plots.some(function(row){ return row.id === monitoring.plotId && row.monitoringEce && row.ECe === monitoring.ece; })) {
      state.monitoring = monitoring;
    }
    if (state.plots.some(function(r){ return r.id === draft.selected; })) state.selected = draft.selected;
    return state;
  }

  function baselineSnapshot(scenario, customize){
    var draft = createDraft();
    if (scenario === 'reduced') draft.params.waterCap = 30;
    if (customize) customize(draft);
    return scenarioSnapshot(draft, compute(draft));
  }

  var calculator = {createDraft, restoreDraft, compute, scenarioSnapshot, baselineSnapshot, runChecks, clone, DEFAULT_PARAMS, DEFAULT_PLOTS, SIMULATION_CHECKS};
  if (typeof window !== 'undefined') window.SoilGroupCalculator = calculator;
  if (typeof module === 'object' && module.exports) module.exports = calculator;
})();
