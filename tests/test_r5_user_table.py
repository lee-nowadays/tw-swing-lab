"""第五輪 B 使用者表另產（r5_user_table）：只讀鎖定的主檔、第 3 欄照登記算全期、第 9 欄和第 6 欄同方向、不出現 -0.0。"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

import test_r5_walk as TW
from twswing.research import r4_risk as r4
from twswing.research import r5_user_table as U
from twswing.research import r5_walk as W

ROOT = Path(__file__).resolve().parents[1]
REG = json.loads((ROOT / "config" / "r5_b_registration.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 數字格式

def test_no_negative_zero_and_sign():
    assert U.s1(-0.00045) == "0.0" and U.s1(0.04) == "0.0" and U.s1(-0.04) == "0.0" and U.s1(0.0) == "0.0"
    assert U.s1(-0.0) == "0.0" and U.f1(-0.0) == "0.0" and U.f1(-0.04) == "0.0"
    assert U.s1(2.5) == "+2.5" and U.s1(-2.5) == "-2.5" and U.f1(35.4) == "35.4"
    assert U.s1(0.05000001) == "+0.1" and U.s1(-0.05000001) == "-0.1"


# ---------------------------------------------------------------- 第 9 欄：正負號和第 6 欄同方向

def _q7(drop_plan: float, drop_ref: float) -> dict:
    """照 r5_walk.diff_vs：drop 是負數，max_drawdown_diff＝drop_本 − drop_對照。"""
    return {"max_drawdown_diff": drop_plan - drop_ref, "this_wave_diff": drop_plan - drop_ref}


@pytest.mark.parametrize("plan,ref", [(-0.354, -0.379), (-0.40, -0.35), (-0.3500045, -0.35), (-0.30, -0.30)])
def test_diff_sign_follows_column_6(plan, ref):
    r = {"Q7": {"same_w": _q7(plan, ref), "fifty": _q7(plan, ref)}}
    txt = U.diff_text(r)
    first = txt.split("、")[0]
    col6_plan, col6_ref = -plan * 100, -ref * 100  # 第 6 欄：跌幅寫成正的萬元
    assert "-0.0" not in txt and "+0.0" not in txt
    if round(col6_plan - col6_ref, 1) == 0:
        assert first == "0.0"
    elif col6_plan > col6_ref:  # 本方案跌得比較多 → 正
        assert first.startswith("+")
        assert float(first) == pytest.approx(round(col6_plan - col6_ref, 1))
    else:
        assert first.startswith("-")
        assert float(first) == pytest.approx(round(col6_plan - col6_ref, 1))
    assert len(txt.split("／")) == 2 and all(len(x.split("、")) == 2 for x in txt.split("／"))


def test_diff_row_names_unit_and_direction():
    assert "萬元" in U.DIFF_ROW and "正＝跌得比較多" in U.DIFF_ROW and U.DIFF_ROW.startswith("9 ")


# ---------------------------------------------------------------- 第 3 欄：全期（含熔斷中）離 D 最近

def _touched_walk(core: dict):
    d, st = TW._d_scenario(core=core)
    w, _ = TW.walk(st, d, D=0.30)
    rep = W.walk_report(w, REG, "B")
    brute = min((D - dd, day) for day, dd, D in zip(w.dates, w.dd, w.d_eff) if D is not None)
    return w, rep, brute


def test_closest_counts_breaker_days_and_matches_brute_force():
    """2020-04-27 收盤碰 D；隔天開盤換 0050，當天 0050 收盤再跌 20% → 熔斷中那天才是全期最深。
    逐日暴力算（所有有 D 的日子，不分模式）要和渲染結果相同；舊的只看 normal 日會給正的距離。"""
    w, rep, (gap, day) = _touched_walk({"2020-04-28": 8.0})
    assert day == "2020-04-28" and gap < 0
    assert rep["Q1"]["closest_to_D"]["gap"] > 0  # 舊定義：只看熔斷外，碰過 D 也是正的
    c = U.closest_all_period(rep)
    assert c["touched"] and c["date"] == day and c["gap"] == pytest.approx(gap, abs=1e-12)
    txt = U.closest_text(rep)
    assert txt == f"碰過 D：最深超過 {U.f1(-gap * 100)} 個百分點（{day}）"
    assert W._touch_text(rep) != "0 次"


def test_closest_touched_on_trigger_day_only():
    w, rep, (gap, day) = _touched_walk({})
    c = U.closest_all_period(rep)
    assert c["touched"] and c["date"] == day and c["gap"] == pytest.approx(gap, abs=1e-12)
    assert U.closest_text(rep).startswith("碰過 D：最深超過 ")


def test_closest_untouched_uses_normal_days_and_keeps_old_text():
    d, st = TW._d_scenario()
    w, _ = TW.walk(st, d, D=0.60)
    rep = W.walk_report(w, REG, "B")
    assert not rep["Q1"]["episodes"]
    gap, day = min((D - dd, x) for x, dd, D in zip(w.dates, w.dd, w.d_eff) if D is not None)
    assert U.closest_text(rep) == W._closest_text(rep) == f"{U.f1(gap * 100)} 個百分點（{day}）"


def test_closest_refuses_when_deepest_breaker_day_cannot_be_proved():
    """熔斷中最深那天沒有事件（主檔沒有逐日跌幅）→ 不猜，丟錯。"""
    d = TW.T.bdays("2020-02-03", 520)
    later = d[d.index("2020-04-28") + 3]
    w, rep, (gap, day) = _touched_walk({later: 8.0})
    assert day == later
    with pytest.raises(U.RenderError):
        U.closest_text(rep)


def test_closest_refuses_inconsistent_touch_record():
    w, rep, _ = _touched_walk({"2020-04-28": 8.0})
    bad = copy.deepcopy(rep)
    bad["Q1"]["touched_D"] = False
    with pytest.raises(U.RenderError):
        U.closest_all_period(bad)
    bad = copy.deepcopy(rep)
    bad["Q4"]["quant_unit_nav"]["all"]["peak"] = "2099-01-01"  # 高點晚於觸發日：證不出
    for k in bad["Q4"]["quant_unit_nav"]:
        if isinstance(bad["Q4"]["quant_unit_nav"][k], dict) and "peak" in bad["Q4"]["quant_unit_nav"][k]:
            bad["Q4"]["quant_unit_nav"][k]["peak"] = "2099-01-01"
    with pytest.raises(U.RenderError):
        U.closest_all_period(bad)


# ---------------------------------------------------------------- 整張表：欄位、順序、附文照舊

def _synthetic_out():
    d, st = TW._d_scenario(core={"2020-04-28": 8.0})
    plans = {}
    for plan, q in (("A", 0.0), ("B", 0.3), ("C", 0.5)):
        res = {}
        free = W.run_walk(st, TW.T.tg(d, [TW.LEVERED] * len(d)), W.WalkCfg(q=q, controlled=False))
        fifty = W.run_walk(st, TW.T.tg(d, [TW.LEVERED] * len(d)), W.WalkCfg(q=0.5, controlled=False))
        for k, kw in (("main", {"D": 0.60}), ("yearly_d", {"d_schedule": {2020: 0.3, 2021: 0.3}})):
            if q == 0 and k == "yearly_d":
                continue
            w, _ = TW.walk(st, d, q=q, **kw)
            rep = W.walk_report(w, REG, plan)
            rep["Q7"] = {"same_w": W.diff_vs(w, free, REG), "fifty": W.diff_vs(w, fifty, REG)}
            res[k] = rep
        plans[plan] = res
    return {"plans": plans, "fixed_text": REG["fixed_text"], "limits": REG["limits"]}


def test_render_keeps_fields_order_and_fixed_text_only_rows_3_and_9_change():
    out = _synthetic_out()
    new, old = U.render_user_table(out), W.user_table(out)
    nl, ol = new.splitlines(), old.splitlines()
    assert len(nl) == len(ol)
    for a, b in zip(nl, ol):
        if not a.startswith("| "):
            assert a == b  # 表頭分隔、附文、限制 1、2、3、5 照舊
            continue
        ca, cb = a.split(" | "), b.split(" | ")
        assert ca[1] == cb[1]  # 方案順序 A→B→C
        if ca[0].startswith("| 9 "):
            assert ca[0] == "| " + U.DIFF_ROW and "-0.0" not in a
        elif ca[0].startswith("| 3 "):
            assert ca[0] == cb[0]
        else:
            assert a == b
    # 逐年 D 版碰過 D：第 3 欄寫超過多少，和第 2 欄一致；主跑沒碰：舊字樣
    for plan in ("B", "C"):
        row2 = next(x for x in nl if x.startswith(f"| 2 D 碰到幾次 | {plan} |")).split(" | ")
        row3 = next(x for x in nl if x.startswith(f"| 3 全期離 D 最近 | {plan} |")).split(" | ")
        for col in (2, 3):
            assert ("碰過 D" in row3[col]) == (not row2[col].startswith("0 次"))
        assert "碰過 D" in row3[3]
        row9 = next(x for x in nl if x.startswith(f"| 9 ") and x.split(" | ")[1] == plan).split(" | ")
        pv = out["plans"][plan]
        assert row9[2] == U.diff_text(pv["main"]) and row9[3].rstrip(" |") == U.diff_text(pv["yearly_d"])
        for col, k in ((2, "main"), (3, "yearly_d")):  # 正負號：本方案跌幅減 50/50 跌幅，和第 6 欄同方向
            exp = -pv[k]["Q7"]["fifty"]["max_drawdown_diff"] * 100
            got = row9[col].rstrip(" |").split("／")[1].split("、")[0]
            assert got == U.s1(exp) and (got == "0.0" or (got[0] == "+") == (exp > 0))
    assert "期末" not in new and "報酬" not in new and "end_value" not in new
    for k in ("1", "2", "3", "5"):
        assert f"限制 {k}：" + REG["limits"][k] in new
    assert "附文：" + REG["fixed_text"]["q1_main"] in new and "附文：" + REG["fixed_text"]["yearly_bound"] in new


# ---------------------------------------------------------------- 真檔：主檔鎖定、新檔由主檔機械產生

def test_user_table_file_is_rendered_from_locked_main_file():
    if not U.OUT_PATH.exists():
        pytest.skip("還沒產生 r5_b_user_table.json")
    doc = json.loads(U.OUT_PATH.read_text(encoding="utf-8"))
    sha = r4.file_sha256(W.RESULT_PATH)
    assert sha == W.SHA_PATH.read_text(encoding="utf-8").strip() == doc["source_sha256"]
    assert doc["source"] == W.RESULT_PATH.name
    assert U.build() == doc  # 重產一字不差
    main = json.loads(W.RESULT_PATH.read_text(encoding="utf-8"))
    assert main["user_table"] and main["user_table"] != doc["user_table"]  # 主檔原本的表留著
    assert "以本檔為準" in doc["note"] and doc["registration_sha"] == W.REG_SHA256
    t = doc["user_table"]
    assert "-0.0" not in t and "+0.0" not in t
    for line in t.splitlines():
        if line.startswith("| 3 全期離 D 最近 |"):
            plan = line.split(" | ")[1]
            row2 = next(x for x in t.splitlines() if x.startswith(f"| 2 D 碰到幾次 | {plan} |")).split(" | ")
            cols = line.split(" | ")
            for c in (2, 3):
                assert ("碰過 D" in cols[c]) == (not row2[c].startswith("0 次"))


def test_build_refuses_source_sha_mismatch(tmp_path):
    src = tmp_path / "r5_b_replay.json"
    src.write_bytes(W.RESULT_PATH.read_bytes() if W.RESULT_PATH.exists() else b"{}")
    sha = tmp_path / "r5_b_replay.json.sha256"
    sha.write_text("0" * 64 + "\n")
    with pytest.raises(U.RenderError):
        U.build(src, sha)
