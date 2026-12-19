"""第四輪 R4-H1 第 3 題之後：核對主結果沒被動過，再照登記的判讀③算建議占比、產生給使用者看的表。

    PYTHONPATH=src python3 -m twswing.research.r4_q3              # ③：寫 results/r4_risk_q3.json
    PYTHONPATH=src python3 -m twswing.research.r4_q3 --frequency  # ③給完之後：寫第二張小表 results/r4_risk_q3_frequency.json

只讀：config/r4_h1_q3_answer.json、results/r4_risk.json、results/r4_risk.json.sha256、git 紀錄
（只用 git log、git show、git ls-tree、git merge-base --is-ancestor 這類唯讀指令）。不重跑任何模擬。
依序檢查，任一不符就中止並列出（規格 4.1③）：
- C1＝最後一次改到 results/r4_risk.json.sha256 的 commit；C1 之後沒有任何 commit 改過 r4_risk.json 或 .sha256；
- git show C1:results/r4_risk.json.sha256 的值＝目前 results/r4_risk.json 實際算出的 sha256；
- C1 裡沒有答案檔；C2＝第一次加入答案檔的 commit；C1 是 C2 的祖先且 C1 ≠ C2；
- r4_risk.json 的 registration_sha＝登記檔目前的 sha256，且登記檔在 C1 之後沒被改過；
- 答案檔目前的第一筆答案＝C2 裡的第一筆答案（第一次答案不能被改寫，之後改答案只能往後追加）。
- （程式審查必改 1）登記檔 sha256＝寫死的 REG_SHA256，且 git 歷史裡只有 REG_COMMIT 一個 commit 改過登記檔；
  r4_risk.json 的 registration_sha＝REG_SHA256。
- （程式審查必改 2）git 歷史裡改過 r4_risk.json 或 .sha256 的 commit 恰好一個、而且就是 C1
  （擋「主結果跑兩次、各 commit 一次」）。
- （程式審查建議 6）r4_risk.json 的 last_target＝0050（第一張表表頭「規則 2026-11-18 起已出場」才成立）。

答案檔格式：{"answers": [{"max_loss_wan": X, "time": "..."}, ...]}；第一筆是第一次答案，之後每次改答案追加一筆。
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RISK_REL = "results/r4_risk.json"
SHA_REL = "results/r4_risk.json.sha256"
ANSWER_REL = "config/r4_h1_q3_answer.json"
REG_REL = "config/r4_h1_registration.json"
OUT_REL = "results/r4_risk_q3.json"
FREQ_REL = "results/r4_risk_q3_frequency.json"
# 事前登記（8913cf3，已凍結）：登記檔位元組的 sha256 和唯一改過它的 commit。寫死在程式裡，跑的時候核對，不一致就不跑。
REG_SHA256 = "783d8f89e117419e833493f5d3690f0540f7cd694b9a4216c72967c80d8bf8b4"
REG_COMMIT = "8913cf34ba6e6883656ff2bd6a58f19d72784e14"
WAITING = "等第 3 題"
EXPOSURE = {"0": "1.0 倍", "30": "1.3 倍", "50": "1.5 倍", "70": "1.7 倍", "100": "2.0 倍"}
LABEL = {"0": "0%（全 0050）", "30": "30%", "50": "50%（現況）", "70": "70%", "100": "100%"}
DEFINITION = "從最高點算，每 100 萬會少多少（萬元，四捨五入到 0.1 萬）"
HEADER_NOTES = [
    "2015–2026 沒有 2000、2008 那種長空頭，真實可能更深。",
    "拔靴數字是『約 12 年（2,912 個交易日）裡最大的一次』，看越長期間數字越大。",
    "最長沒回到高點、今年這波如果到 2026-12-16 還沒結束，會標『還沒結束，可能更深』。",
    "規則 2026-11-18 起已出場，帳戶全是 0050；現在改占比不用下單，要等下一次進場（或 1 月再平衡）才照新比例。",
]


class Q3Abort(RuntimeError):
    pass


# ---------------------------------------------------------------- git（唯讀）

def _git(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    allowed = {"log", "show", "ls-tree", "merge-base", "rev-parse"}
    if args[0] not in allowed:
        raise ValueError(f"只准唯讀 git 指令：{args[0]}")
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=check)


def _sha256_bytes(b: bytes) -> str:
    import hashlib  # noqa: PLC0415

    return hashlib.sha256(b).hexdigest()


def verify(root: Path = ROOT, reg_sha256: str = REG_SHA256, reg_commit: str = REG_COMMIT) -> dict:
    """4.1③ 的檢查。全部通過回傳 {C1, C2, risk_sha, first_answer}；任一不符 raise Q3Abort（列出全部問題）。
    reg_sha256、reg_commit 只給暫存 repo 測試換掉；正式一律用寫死的登記值。"""
    problems: list[str] = []
    c1 = _git(root, "log", "-n", "1", "--format=%H", "--", SHA_REL).stdout.strip()
    if not c1:
        raise Q3Abort(f"找不到改到 {SHA_REL} 的 commit（主結果還沒 commit）")
    after = _git(root, "log", "--format=%H", f"{c1}..HEAD", "--", RISK_REL, SHA_REL).stdout.split()
    if after:
        problems.append(f"C1 {c1[:8]} 之後有 commit 改過主結果：{[x[:8] for x in after]}")
    touched = _git(root, "log", "--format=%H", "--", RISK_REL, SHA_REL).stdout.split()
    if touched != [c1]:
        problems.append(f"改過主結果（{RISK_REL} 或 {SHA_REL}）的 commit 必須恰好一個且是 C1 {c1[:8]}，"
                        f"實際 {len(touched)} 個：{[x[:8] for x in touched]}（主結果只能跑一次、commit 一次）")
    in_c1 = _git(root, "ls-tree", "--name-only", c1, "--", RISK_REL, SHA_REL, ANSWER_REL).stdout.split()
    if RISK_REL not in in_c1:
        problems.append(f"C1 {c1[:8]} 裡沒有 {RISK_REL}")
    if ANSWER_REL in in_c1:
        problems.append(f"C1 {c1[:8]} 裡已經有答案檔（答案先存在）")
    want = _git(root, "show", f"{c1}:{SHA_REL}", check=False).stdout.strip()
    risk_path = root / RISK_REL
    if not risk_path.exists():
        raise Q3Abort(f"{RISK_REL} 不存在")
    have = _sha256_bytes(risk_path.read_bytes())
    if want != have:
        problems.append(f"{RISK_REL} 的 sha256 跟主結果 commit C1 的 {SHA_REL} 不符")
    added = _git(root, "log", "--diff-filter=A", "--format=%H", "--reverse", "--", ANSWER_REL).stdout.split()
    if not added:
        raise Q3Abort(f"答案檔 {ANSWER_REL} 還沒 commit：{WAITING}")
    c2 = added[0]
    if c2 == c1:
        problems.append("答案檔跟主結果在同一個 commit（答案必須在主結果之後才 commit）")
    elif _git(root, "merge-base", "--is-ancestor", c1, c2, check=False).returncode != 0:
        problems.append(f"主結果 commit C1 {c1[:8]} 不是答案 commit C2 {c2[:8]} 的祖先（答案早於主結果）")
    risk = json.loads(risk_path.read_text(encoding="utf-8"))
    reg_sha = _sha256_bytes((root / REG_REL).read_bytes())
    if reg_sha != reg_sha256:
        problems.append(f"登記檔目前的 sha256 跟寫死的登記值 {reg_sha256[:8]}… 不同")
    if risk.get("registration_sha") != reg_sha:
        problems.append("r4_risk.json 的 registration_sha 跟登記檔目前的 sha256 不同")
    if risk.get("registration_sha") != reg_sha256:
        problems.append(f"r4_risk.json 的 registration_sha 不是寫死的登記值 {reg_sha256[:8]}…")
    reg_commits = _git(root, "log", "--format=%H", "--", REG_REL).stdout.split()
    if reg_commits != [reg_commit]:
        problems.append(f"改過登記檔的 commit 必須只有 {reg_commit[:8]}，實際：{[x[:8] for x in reg_commits]}")
    reg_after = _git(root, "log", "--format=%H", f"{c1}..HEAD", "--", REG_REL).stdout.split()
    if reg_after:
        problems.append(f"登記檔在 C1 之後被改過：{[x[:8] for x in reg_after]}")
    if risk.get("last_target") != "0050":
        problems.append(f"r4_risk.json 的 last_target 是 {risk.get('last_target')!r}，不是 0050："
                        "第一張表表頭「規則 2026-11-18 起已出場」不成立")
    first = None
    try:
        at_c2 = json.loads(_git(root, "show", f"{c2}:{ANSWER_REL}").stdout)
        now = json.loads((root / ANSWER_REL).read_text(encoding="utf-8"))
        first = at_c2["answers"][0]
        if now["answers"][0] != first:
            problems.append("答案檔的第一筆答案跟 C2 不同（第一次答案不能改寫，只能往後追加）")
    except (KeyError, IndexError, ValueError, subprocess.CalledProcessError, OSError) as e:
        problems.append(f"讀不懂答案檔：{e}")
    if problems:
        raise Q3Abort("；".join(problems))
    return {"c1": c1, "c2": c2, "risk_sha": have, "first_answer": first, "risk": risk, "registration_sha": reg_sha}


# ---------------------------------------------------------------- 判讀③、表

def _num(risk: dict, w: str) -> dict:
    a = risk["actual"][w]["all"]
    boot = risk["bootstrap"]["60"]["weights"][w]["drawdown"]
    return {"hist_yuan": a["drawdown"]["yuan"], "p50_yuan": boot["P50"]["yuan"], "p95_yuan": boot["P95"]["yuan"]}


def recommend(risk: dict, x_wan: float) -> dict:
    """③：登記的 5 個占比中，「這個占比和所有比它低的占比」的歷史最多少和拔靴 L60 P95 都 ≤ X 萬的最高者。
    比較用表上顯示的數字（元已四捨五入到千元，換成萬元就是 0.1 萬）。0% 也不符合 → 建議 0% 並說明。"""
    ws = sorted(risk["actual"], key=lambda k: int(k))
    ok_upto = []
    for w in ws:
        n = _num(risk, w)
        fits = n["hist_yuan"] / 10_000 <= x_wan + 1e-9 and n["p95_yuan"] / 10_000 <= x_wan + 1e-9
        ok_upto.append(fits and (not ok_upto or ok_upto[-1]))
    best = [w for w, ok in zip(ws, ok_upto) if ok]
    if not best:
        return {"weight": "0", "fits": False,
                "text": f"連全 0050（0%）的歷史最多少或拔靴 P95 都超過 {x_wan} 萬；建議 0%，但要知道這個數字仍可能超過你能接受的"}
    w = best[-1]
    return {"weight": w, "fits": True,
            "text": f"建議 ETF 規則占比 {LABEL[w]}（只給你選，不改規則、不改模擬帳戶）；想要 40%、60% 這類要下一輪另外登記"}


def user_table(risk: dict | None, answer: dict | None) -> dict | str:
    """4.2 第一張表。第 3 題沒答 → 只回傳「等第 3 題」，不含任何數字。表裡沒有年化、Sharpe。"""
    if not answer or risk is None:
        return WAITING
    rows = []
    for w in sorted(risk["actual"], key=lambda k: int(k)):
        a = risk["actual"][w]
        n = _num(risk, w)
        uw = a["all"]["underwater"]
        ev = a["all"].get("events") or []
        now = ev[-1] if ev else None
        night = a.get("worst_night")
        rows.append({
            "占比": LABEL[w], "規則進場時帳戶曝險": EXPOSURE[w],
            "歷史最多少": round(n["hist_yuan"] / 10_000, 1),
            "拔靴 P50": round(n["p50_yuan"] / 10_000, 1),
            "拔靴 P95": round(n["p95_yuan"] / 10_000, 1),
            "最差一年": round(a["all"]["worst_year"]["yuan"] / 10_000, 1),
            "最長沒回到高點（天）": uw["longest_days"],
            "還在水下（天）": uw.get("ongoing_days"),
            "最壞一天": round(a["all"]["worst_1d"]["yuan"] / 10_000, 1),
            "最壞一晚（開盤）": None if not night else round(night["yuan"] / 10_000, 1),
            "2026 年 9 月起這波": None if not now else round(now["yuan"] / 10_000, 1),
            "這波備註": None if not now else now["note"],
        })
    return {"definition": DEFINITION, "notes": HEADER_NOTES, "rows": rows}


def frequency_table(risk: dict | None, answer: dict | None) -> dict | str:
    """4.2 第二張小表（下單頻率，w＝50%）：③給完之後才給；沒答回傳「等第 3 題」。
    欄：歷史最多少（萬）、年化÷最大跌幅相對每天版的比例（判讀①用的未四捨五入值，這裡顯示到 4 位）。
    5 相位那列兩欄都報範圍 [最小, 最大]，不挑。"""
    if not answer or risk is None:
        return WAITING
    j = risk["judgement"]
    j1 = j["1_weekly"]
    wk = risk["weekly"]
    wan = lambda y: round(y / 10_000, 1)  # noqa: E731
    ph_yuan = wk["phases"]["50"]["drawdown_yuan"]
    return {"note": "根據 14 次換檔，其中 3 次在 2026-11 的 8 個交易日內",
            "rows": [
                {"版本": "每天", "歷史最多少": wan(risk["actual"]["50"]["all"]["drawdown"]["yuan"]),
                 "相對每天版": 1.0},
                {"版本": "晚一天", "歷史最多少": wan(risk["delay"]["50"]["all"]["drawdown"]["yuan"]),
                 "相對每天版": j["ratio_delay_50"]},
                {"版本": "每週（主版本）", "歷史最多少": wan(wk["main"]["50"]["all"]["drawdown"]["yuan"]),
                 "相對每天版": j1["ratio_main"]},
                {"版本": "每週（5 相位範圍）", "歷史最多少": [wan(min(ph_yuan)), wan(max(ph_yuan))],
                 "相對每天版": [min(j1["ratio_phases"]), max(j1["ratio_phases"])]},
                {"版本": "每週（拿掉最有利一次）",
                 "歷史最多少": wan(wk["drop_best"]["50"]["all"]["drawdown"]["yuan"]),
                 "相對每天版": j1["ratio_drop_best"]},
            ]}


def main(root: Path = ROOT, frequency: bool = False, reg_sha256: str = REG_SHA256,
         reg_commit: str = REG_COMMIT) -> int:
    """frequency＝False：③（寫 OUT_REL）。frequency＝True：③給完之後（OUT_REL 已存在）另寫第二張小表 FREQ_REL（4.3 第 4 步）。
    兩種都先重新跑完 verify 的全部檢查。"""
    ans_path = root / ANSWER_REL
    if not ans_path.exists():
        print(WAITING)
        return 0
    try:
        v = verify(root, reg_sha256, reg_commit)
    except Q3Abort as e:
        print(f"中止：{e}")
        return 1
    risk = v["risk"]
    first = v["first_answer"]
    if frequency:
        if not (root / OUT_REL).exists():
            print(f"中止：{OUT_REL} 還沒有（③還沒給），第二張小表要在③給完之後才給")
            return 1
        out = {"registration_sha": v["registration_sha"], "risk_json_sha256": v["risk_sha"], "risk_commit": v["c1"],
               "answer_commit": v["c2"], "frequency_table": frequency_table(risk, first)}
        (root / FREQ_REL).write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"寫好 {FREQ_REL}")
        return 0
    now = json.loads(ans_path.read_text(encoding="utf-8"))["answers"]
    rec = recommend(risk, float(first["max_loss_wan"]))
    if len(now) > 1:
        rec["changed"] = f"改過答案（原 {first['max_loss_wan']} 萬）"
    out = {"registration_sha": v["registration_sha"], "risk_json_sha256": v["risk_sha"], "risk_commit": v["c1"],
           "answer_commit": v["c2"], "q3_answer": {"first": first, "history": now[1:]}, "recommendation": rec,
           "table": user_table(risk, first)}
    (root / OUT_REL).write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"寫好 {OUT_REL}")
    return 0


if __name__ == "__main__":
    sys.exit(main(frequency="--frequency" in sys.argv[1:]))
