"""C4 人造路徑的產生方式。**看任何 C4 結果之前寫定**（執行時把這個檔案的 sha256 記進 out/famC.json）。

共同設定
- 加權、0050 每天報酬相同（不加股息；登記寫的「年化 0%」就是 0050 也 0%）；正二每天 = 2×0050 − 2.5%/250（同先前 2003–2014 摘要的費用假設）。
- 開盤：隔夜缺口 = 當天報酬的一半（跳空情境的那一天 = 全部）。正二的缺口 = 2×0050 的缺口。
- 前 200 天暖機，績效從第 200 天收盤起算。每年 250 天。成本同基本成本。固定比例每 20 天調回。
- 雜訊：骨架＋布朗橋（每一段頭尾都剛好落在指定點），每天標準差寫在情境裡；每個情境 1,000 條，種子固定 20261225。另跑一條沒有雜訊的骨架。

盤整（12 格）：P = 100×(1+A·sin(2πt/T+φ))，T∈{40,80,120,200}，A∈{5,10,15%}，績效期 1,200 天（每個週期都是整數圈）。
- 無雜訊版 φ=0；雜訊版 φ 均勻隨機，log 價加 AR(1) 雜訊（ρ=0.98、每天衝擊 0.8%，起點取平穩分布）。
下跌情境（先 500 天、年化 +20%、每天波動 1.0%，所以高點時規則應該拿正二）：
- 慢跌50：每段(總報酬, 天數) −25%/125、+15%/60、−28%/150、+18%/60、−28%/150、+10%/30、最後一段 50 天到高點的 0.50；波動 1.6%。
  之後 500 天年化 +20%（波動 1.0%）。共 625 天下跌＝2.5 年。
- 慢跌65：同樣骨架，跌段改 −32%、−36%、−36%，最後到 0.35（台股 2000–01 約 −66%）。
- 2008型：用加權大約的轉折點（憑記憶，不是讀資料）9809→7400(60 天)→9295(78 天)→4090(130 天)→6950(128 天)→8350(155 天)；下跌三段波動 2.0%，回升兩段 1.6%。
- 1990型55：240 天 −55%：−30%/30、+20%/15、−35%/40、+25%/20、−30%/40、+20%/15、−20%/30、+12%/15、最後 35 天到 0.45；波動 2.5%。之後 250 天年化 +20%（1.6%）。
- 1990型75：同樣反彈，跌段 −35%、−42%、−42%、−30%，最後 35 天到 0.25。
跳空：先 500 天多頭（同上），第 501 天開盤直接跳空 −10% 或 −20%、當天盤中 0；之後三種：
  V＝60 天回到跳空前、再 190 天年化 +20%；續漲＝從低點 250 天年化 +20%；續跌＝120 天再跌 20%、再 130 天持平。波動 V/續漲 1.2%、續跌 1.6%。

格子＝情境（12 盤整＋5 下跌＋6 跳空＝23）。每格報：無雜訊版的 F1–F4、雜訊版 1,000 條裡 F1–F4 的比例；分級用「雜訊版失效比例>50% 的格子算失效格」。
下跌情境另報只看高點→谷底那段。
"""
import numpy as np

FEE = 0.025
NP = 1000
SEED = 20261225


def _bridge(rng, n, sd, P):
    if sd == 0:
        return np.zeros((n, P))
    z = rng.normal(0, sd, (n, P)).cumsum(0)
    t = np.arange(1, n + 1)[:, None] / n
    return z - t * z[-1]


def legs_to_log(legs, rng, P, noisy):
    """legs: [(log 變動, 天數, 波動)] → log 價 [天+1, P]"""
    out = [np.zeros((1, P))]; base = 0.0
    for dl, n, sd in legs:
        t = np.arange(1, n + 1)[:, None] / n
        out.append(base + dl * t + _bridge(rng, n, sd if noisy else 0, P)); base += dl
    return np.vstack(out)


BULL = (500 / 250 * np.log(1.2), 500, 0.010)


def _decline(moves, days, final_days, final_level, sd):
    L = [(np.log(1 + m), d, sd) for m, d in zip(moves, days)]
    cum = sum(x[0] for x in L)
    return L + [(np.log(final_level) - cum, final_days, sd)]


def scenarios():
    S = {}
    up = lambda n, sd: (n / 250 * np.log(1.2), n, sd)
    d = [125, 60, 150, 60, 150, 30]
    S["慢跌50"] = dict(legs=[BULL] + _decline([-.25, .15, -.28, .18, -.28, .10], d, 50, .50, .016) + [up(500, .010)], peak=500, trough=500 + 625)
    S["慢跌65"] = dict(legs=[BULL] + _decline([-.32, .15, -.36, .18, -.36, .10], d, 50, .35, .016) + [up(500, .010)], peak=500, trough=500 + 625)
    lv = [9809, 7400, 9295, 4090, 6950, 8350]; dd = [60, 78, 130, 128, 155]; sd = [.02, .02, .02, .016, .016]
    S["2008型"] = dict(legs=[BULL] + [(np.log(lv[i + 1] / lv[i]), dd[i], sd[i]) for i in range(5)], peak=500, trough=500 + 268)
    d = [30, 15, 40, 20, 40, 15, 30, 15]
    S["1990型55"] = dict(legs=[BULL] + _decline([-.30, .20, -.35, .25, -.30, .20, -.20, .12], d, 35, .45, .025) + [up(250, .016)], peak=500, trough=740)
    S["1990型75"] = dict(legs=[BULL] + _decline([-.35, .20, -.42, .25, -.42, .20, -.30, .12], d, 35, .25, .025) + [up(250, .016)], peak=500, trough=740)
    for j in (.10, .20):
        J = (np.log(1 - j), 1, 0)
        S[f"跳空{j:.0%}_V"] = dict(legs=[BULL, J, (-np.log(1 - j), 60, .012), up(190, .012)], jump=501, peak=500, trough=501)
        S[f"跳空{j:.0%}_續漲"] = dict(legs=[BULL, J, up(250, .012)], jump=501, peak=500, trough=501)
        S[f"跳空{j:.0%}_續跌"] = dict(legs=[BULL, J, (np.log(.8), 120, .016), (0.0, 130, .016)], jump=501, peak=500, trough=621)
    return S


def range_path(T, A, rng, P, noisy, pre=200, H=1200):
    """回傳 log 價；第 pre−1 天是起點（t=0）。"""
    t = np.arange(-(pre - 1), H + 1)[:, None]
    phi = rng.uniform(0, 2 * np.pi, P)[None, :] if noisy else np.zeros((1, P))
    x = np.log(1 + A * np.sin(2 * np.pi * t / T + phi))
    if noisy:
        rho, s = .98, .008
        u = np.empty((len(t), P)); u[0] = rng.normal(0, s / np.sqrt(1 - rho**2), P)
        e = rng.normal(0, s, (len(t), P))
        for i in range(1, len(t)):
            u[i] = rho * u[i - 1] + e[i]
        x = x + u
    return x


def to_inputs(x, jump=None):
    """log 價 → simulate() 的輸入。jump：該天的報酬全部發生在隔夜。"""
    Tc = 100 * np.exp(x - x[0])
    r = np.zeros_like(Tc); r[1:] = Tc[1:] / Tc[:-1] - 1
    share = np.full((len(Tc), 1), .5)
    if jump is not None:
        share[jump] = 1.0
    g = r * share
    return Tc, g, r, 2 * g, 2 * r - FEE / 250, np.ones_like(Tc, bool)
