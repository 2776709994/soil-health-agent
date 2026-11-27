from engine.ledger import investment_ledger


def test_material_conversion_uses_shared_straw_supply_and_distinct_wet_basis():
    plan = [
        {"plot_id": "S01", "area_mu": 30, "route": "A"},
        {"plot_id": "S03", "area_mu": 30, "route": "B"},
    ]
    result = investment_ledger(plan, water_cap=40, straw_supply_t=25)
    first_year_a, second_year_a, first_year_b, second_year_b = result["rows"]
    compost = next(item for item in first_year_a["materials"] if item["product"] == "compost")
    char = next(item for item in first_year_b["materials"] if item["product"] == "biochar")

    # 30 亩 = 2 ha。每年 3 t 堆肥需 6 t 干秸秆，首年 6 t 生物炭需 20 t 干秸秆。
    assert compost["product_dry_t"] == 3
    assert compost["input_dry_t"] == 6
    assert compost["product_wet_t"] == 4.2857
    assert char["product_dry_t"] == 6
    assert char["input_dry_t"] == 20
    assert result["resources"]["straw"]["shortage_dry_t"] == 7
    assert result["resources"]["manure"]["demand_dry_t"] == 24
    assert len(second_year_a["materials"]) == 2
    assert [item["product"] for item in second_year_b["materials"]] == ["manure"]


def test_yearly_water_budget_and_conditional_drainage_are_auditable():
    plan = [{"plot_id": "S04", "area_mu": 40, "route": "C", "water_m3_mu_by_year": [0, 34]}]
    base = investment_ledger(plan, water_cap=40, budget_cny=100_000)
    reduced = investment_ledger(plan, water_cap=30, budget_cny=50_000)
    # 40×1200 排水，40×34×0.65 水费，两年 2×2000 监测和 40×40×2 管理。
    assert base["total_cny"] == 56_084
    assert base["cny_per_mu"] == 1_402.1
    assert base["water_m3_by_year"] == [0, 1360]
    assert base["within_budget"] and base["within_water_cap"]
    assert not reduced["within_budget"] and not reduced["within_water_cap"]
    assert all(row["conditional"] and not row["materials"] for row in base["rows"])
