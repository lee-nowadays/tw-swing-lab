# Adversarial review: research_shallower (branch research/shallower-falls-1225, HEAD 8c1c72e)

Verdict: the code is right and has no look-ahead, and P2 does pass the six gates as written. The label "6/6 passed" is much weaker than it sounds.
P2 = always 0.5x less exposure than R0. The smaller falls are real but mechanical. "Better than just holding less" is not established.

## 1. Code versus PREREG (scripts t1, t6, t7)
All 69 single-market settings reproduce to 0 difference. The other 3 (P13) were read, not re-run end to end. No mismatch flips a P2 gate.
| Where | Issue | Effect |
|---|---|---|
| lib.py:133 P12 | "Last trading day of week" comes from the next date in the data; live use needs the holiday calendar | Only the final row of a truncated series differs. P12 passes 0 gates either way |
| lib.py:108 P9 | 250-day high uses min_periods=1, so days 200-249 use a shorter window | Early warm-up only. P9 passes 1 gate |
| lib.py:191-193 | 5-point drift test uses prior-close weights; PREREG does not say | P2 with drift 0/2/5/10%/none: 24.4-24.9%, MDD -34.0 to -35.8. With no rebalancing MDD is -35.75, so gate 1 fails (9.4) |
| run.py:24, PREREG gate 6 | P13 counts about 143 monthly rebalances, so it always exceeds 12 trade days a year; its US test is also "not run", which counts as a fail (gates.py:28-30) | P13 could never pass gates 4 or 6. Design flaw, not a bug. P13 also fails gate 2 (-7.5) |
| lib.py:21 | US costs have no commission or dividend withholding tax | P13 slightly flattered |
| lib.py:281 frontier | Clamping and interpolation match the PREREG text | none |
| run_old.py | Not re-runnable here (needs FinMind). Logic read only | 2003-14 numbers not independently reproduced |
Signals, warm-up, next-open fills, halts (5 days 2025-06, 4 days 2026-03; P2 never switches into one), costs, P13 date alignment (last US day strictly before the TW day), FX and synthetic 2x: consistent.

## 2. Look-ahead
Truncation at 40 random TW dates and 10 QQQ dates for the 69 settings, plus 40 dates for the P13 QQQ signal: identical, except P12's last row (above).
Prior knowledge is the real problem:
- P2's exact rule (50% 2x + 50% 0050 on; 50% 0050 + 50% cash off) was already run as cell A6 off_half_w50% on origin/research/rules-stress-1225 (commit 05:24 UTC; PREREG 13:29 UTC). Result there: 24.6% / -34.2% (R0 30.4 / -45.2), so 11.0 shallower and 5.8 less return. Gates were then set at 10 and 6.
- PREREG line 12 cites the A6 grid and says it "seen something very like" P2, but does not mark P2 as tried (P1, P3, P13 are) and does not quote the numbers. Gates 1 and 2 on Taiwan were therefore not a test for P2. I cannot tell whether thresholds were chosen with this in mind.

## 3. Luck (P2)
Margins: gate 1 11.2 vs 10; gate 2 -5.70 vs -6; gate 3 full 2.6 vs 1; gate 3 2003-14 +0.25 vs 0; gate 4 US exactly 4/5 (SMH 8.2, DIA 11.5); gate 6 673 vs 673 days (tie).
- 2x drag: 2003-14 edge is +0.25 at 2.5% and -0.32 at 4%. Break-even is about 3.15% (linear). Real 00631L versus 2x0050 in 2015-26 averages 3.3%. Gate 3 fails at 4% and probably at the measured drag. The measured figure swings from -12 to +27 points a year, because the fund does not track 2x0050 closely.
- End date: end the data on 2026-09-30 and P2 is only 8.8 shallower and 7.8 lower in return: fails gates 1 and 2. On 2026-11-17 the gap was 8.4 (-31.75 vs -40.11). It exceeds 10 only because of 11-18 to 11-20, three days at half cash. Of 93 monthly end dates since 2019, gates 1, 2 (return loss), 3 (full) and 6 (underwater) hold together on 12.
- Start date: from 2016 the return gap is -6.6 (fails gate 2). Restarts give -3.0 to -9.4; 5 of 9 exceed 6. Nine restarts share one drawdown (2026-11-20), so they are one observation.
- Synthetic 2x since 2015 (2.5%): return gap -7.0, fails gate 2.
- MA x band, 44 cells, P2 vs same-cell R0: >=10 shallower 91%; edge >=1 in 55%; edge negative for most n>=225 (down to -2.8). Gate 5's neighbours never varied MA or band for P2.
- Drop one fall: 2022 -> edge 0.6 (fails gate 3) and return gap -8.1; 2026 -> 8.8 shallower. Dropping any one fall gives a gap of -7.8 to -8.1.
- Costs: slip 0.3-1.0% fine (edge 3.1-4.1). Delay 1 day fine; 2 or 5 days edge -0.2 / -0.5.
- US, 21 tickers: shallower/return gate 20/21, but edge positive in 8/21 and P2 beats plain 1x in 9/21. In the five registered tickers edge is negative in IWM, SMH, DIA. Gate 4 never tested edge in the US. Starting 2003 only 2/5 tickers pass; starting 2010 only 1/5.
- PREREG's own "choose on 2015-2021" rule rejects P2 (return gap -7.5) and picks P3, which then falls 43.0%.

Statistics (t5; stationary bootstrap, 20/60/120-day blocks)
- P2 minus 73% R0 + 27% cash (same average exposure): +1.6%/yr, 95% CI -0.2 to +3.4, t 1.7.
- P2 minus 70% R0 + 30% cash (same realised MDD): +2.3%/yr, CI 0.4 to 4.2, t 2.3. The 70% is fitted to one realised path.
- Edge with the frontier recomputed on each path: median 2.0, 95% CI -2.6 to +6.9; P(<=0) 14-24%.
- Family-wise p for P2's edge: 0.55-0.83 across 12 main versions, 0.83-0.97 across 69 settings.
- P(P2 shallower than R0) 100%; P(>=10 shallower) 74-79%; P(return loss <=6) 50-55%; TW gates 1-3 (full period) together about 1/3.

## 4. New or relabelled
- P2 = half P3 + half 0050 buy-and-hold, exactly. That is the archived "0050+正二各半 (P1)" (40-day MA, 24.3%/-29.8%) with a 200-day +/-2% signal and rebalancing. Also equals R0 minus 0.5x at all times (2.0->1.5, 1.0->0.5).
- Half-cash step versus P1: return difference -0.05%/yr (CI about -2.6 to +2.5), MDD 2.6 shallower. It rests on 8 off-periods; only 2022 and Nov-Dec 2026 helped materially.

Supported: P2 falls less than R0 in every fall tested, about 11 points at the worst, for about 6 points less a year (2015-26). End wealth 13.9x vs 23.8x (-41%).
Overclaims: "passed six independent tests", "better timing", "new rule", "as safe as 0050" (2026 fall: -34.0 vs -27.5), "works in the US".
