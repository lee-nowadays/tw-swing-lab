"""分析師程式審查必改 2：模擬帳戶的帳本指紋＝策略設定＋PAPER_COSTS＋引擎修正開關，
換成本（N2）或換引擎那天 config_history 自動多一筆，不用改資料庫 schema。"""

import ast
import dataclasses
from pathlib import Path

from synthetic import fake_universe
from twswing.analysis.panel import build_panel
from twswing.sim import paper as sim
from twswing.sim.engine import FORWARD_FIXES, LEGACY_FIXES, Costs
from twswing.sim.portfolios import Context, StrategyConfig

ROOT = Path(__file__).resolve().parents[1]


def _ctxs():
    prices, inst, rev, info = fake_universe(5, start="2023-01-01")
    panel = build_panel(prices, None, inst, rev, info)
    cfg = StrategyConfig.load()
    return Context(panel, cfg, LEGACY_FIXES), Context(panel, cfg, FORWARD_FIXES), panel, cfg


def test_fingerprint_covers_strategy_costs_and_fixes():
    legacy, fwd, panel, cfg = _ctxs()
    a = sim.ledger_fingerprint(fwd)
    assert len(a) == 12 and a == sim.ledger_fingerprint(fwd)
    assert a != sim.ledger_fingerprint(legacy)  # 換引擎
    assert a != sim.ledger_fingerprint(fwd, Costs())  # 換成本（N2 之前用的是引擎預設成本）
    other = Context(panel, dataclasses.replace(cfg, max_positions=4), FORWARD_FIXES)
    assert a != sim.ledger_fingerprint(other)  # 換策略設定
    assert a != cfg.fingerprint()  # 跟舊帳本（只有策略設定）的指紋不同 → 切換那天一定多一筆
    parts = sim.ledger_parts(fwd)
    assert parts == {"strategy": cfg.fingerprint(), "costs": dataclasses.asdict(sim.PAPER_COSTS),
                     "engine_fixes": FORWARD_FIXES.to_dict()}


def test_switch_day_is_recorded_automatically():
    legacy, fwd, _, cfg = _ctxs()
    # 舊帳本：config_hash 只有策略設定的指紋
    prev = {"skipped": [], "config_hash": cfg.fingerprint(),
            "config_history": [{"from": "2026-12-01", "hash": cfg.fingerprint()}]}
    fp, parts = sim.ledger_fingerprint(fwd), sim.ledger_parts(fwd)
    out = sim.ledger_state(prev, [], fp, "2027-01-05", parts)
    assert out["config_history"] == [{"from": "2026-12-01", "hash": cfg.fingerprint()},
                                     {"from": "2027-01-05", "hash": fp, "parts": parts}]
    assert out["config_hash"] == fp
    nxt = sim.ledger_state(out, [], fp, "2027-01-06", parts)  # 隔天沒換：不多記
    assert nxt["config_history"] == out["config_history"]
    back = sim.ledger_state(nxt, [], sim.ledger_fingerprint(legacy), "2027-01-07", sim.ledger_parts(legacy))
    assert [h["from"] for h in back["config_history"]] == ["2026-12-01", "2027-01-05", "2027-01-07"]
    assert back["config_history"][-1]["parts"]["engine_fixes"] == LEGACY_FIXES.to_dict()


def test_web_paper_step_uses_ledger_fingerprint():
    # web/paper.py 要 sqlalchemy（本機沒有），讀原始碼確認 step 用的是帳本指紋，不是只有策略設定
    tree = ast.parse((ROOT / "src" / "twswing" / "web" / "paper.py").read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "step")
    src = ast.unparse(fn)
    assert "fp, parts = (sim.ledger_fingerprint(ctx), sim.ledger_parts(ctx))" in src
    assert "cfg.fingerprint()" not in src
    assert "ledger_state(prev, skipped, fp, day, parts)" in src


def test_web_paper_step_catch_up_starts_from_updated_on():
    # 帳戶狀態最上層沒有 last_date（在每個 sleeve 裡），step 要用 updated_on 算補跑起點（跟 daily.step_portfolios 一樣）；
    # 原本讀 _state(r).get("last_date") 永遠是 None：除權息查不到、也不會逐日重建（F4a／F4b 失效）
    assert "last_date" not in sim.ledger_state({}, [], "x", "2027-01-05")
    tree = ast.parse((ROOT / "src" / "twswing" / "web" / "paper.py").read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "step")
    src = ast.unparse(fn)
    assert "last_dates = [r['updated_on'] for r in rows.values()]" in src
    assert "'last_date'" not in src and '"last_date"' not in src
    save = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "save_account")
    state = next(n.value for n in ast.walk(save) if isinstance(n, ast.Assign)
                 and getattr(n.targets[0], "id", "") == "state")
    keys = {k.value for k in state.keys if isinstance(k, ast.Constant)}
    assert keys == {"sleeves", "plan", "capital", "round"}  # 存進去的狀態最上層沒有 last_date
