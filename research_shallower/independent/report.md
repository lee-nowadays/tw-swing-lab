# Independent recomputation (spec + raw data only)

| 版本 | 全期 CAGR | MDD | 交易天 | 套牢天 | 15-21 CAGR | MDD | 交易 | 套牢 | 22-26 CAGR | MDD | 交易 | 套牢 | 2020 | 2022 | 2024-25 | 2026 | 四段平均 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| R0 | 30.38 | -45.16 | 14 | 673 | 29.54 | -37.29 | 7 | 462 | 31.58 | -45.16 | 7 | 673 | -37.29 | -38.42 | -38.57 | -45.16 | -39.86 |
| 0050 | 18.36 | -33.96 | 0 | 759 | 15.45 | -28.22 | 0 | 469 | 22.57 | -33.96 | 0 | 759 | -28.22 | -32.90 | -26.52 | -27.51 | -28.79 |
| 00631L | 30.10 | -55.14 | 0 | 738 | 32.10 | -52.13 | 0 | 499 | 27.33 | -55.14 | 0 | 738 | -52.13 | -51.06 | -55.14 | -49.30 | -51.91 |
| P1 | 24.73 | -36.55 | 20 | 709 | 22.67 | -33.10 | 10 | 462 | 27.69 | -36.55 | 10 | 709 | -33.10 | -35.80 | -33.00 | -36.55 | -34.61 |
| P2 | 24.58 | -34.23 | 22 | 673 | 22.06 | -25.27 | 11 | 498 | 28.21 | -34.23 | 11 | 673 | -25.27 | -24.96 | -24.72 | -34.23 | -27.30 |
| P3 | 29.99 | -43.01 | 15 | 512 | 28.23 | -24.65 | 8 | 499 | 32.50 | -43.01 | 7 | 512 | -22.56 | -16.97 | -23.35 | -40.76 | -25.91 |
| P4 | 24.99 | -37.25 | 46 | 777 | 19.34 | -27.68 | 28 | 651 | 33.40 | -37.25 | 18 | 497 | -20.65 | -17.94 | -32.57 | -32.89 | -26.01 |
| P8 | 27.89 | -41.69 | 26 | 673 | 27.41 | -37.29 | 12 | 462 | 28.57 | -41.69 | 14 | 673 | -37.29 | -38.42 | -33.11 | -41.69 | -37.63 |
| P9 | 25.81 | -43.95 | 38 | 1024 | 24.62 | -33.30 | 17 | 499 | 27.50 | -41.30 | 21 | 696 | -33.30 | -38.42 | -40.52 | -39.12 | -37.84 |
| P10 | 17.88 | -37.60 | 73 | 738 | 16.85 | -36.35 | 42 | 660 | 19.34 | -37.60 | 31 | 738 | -36.35 | -37.29 | -34.03 | -20.78 | -32.11 |
| P2 L40 | 23.39 | -32.17 | 22 | 673 | 20.60 | -24.28 | 11 | 498 | 27.43 | -32.17 | 11 | 673 | -24.28 | -24.35 | -23.39 | -32.17 | -26.05 |
| P2 L60 | 25.89 | -35.74 | 22 | 543 | 23.47 | -26.26 | 11 | 471 | 29.38 | -35.74 | 11 | 543 | -26.26 | -25.60 | -25.93 | -35.74 | -28.38 |
| P2 off0 | 23.93 | -34.05 | 21 | 542 | 21.15 | -20.96 | 11 | 542 | 27.94 | -34.05 | 10 | 514 | -17.59 | -13.63 | -16.59 | -32.28 | -20.02 |
| P2 off25 | 24.22 | -33.23 | 21 | 543 | 21.61 | -21.42 | 11 | 499 | 27.99 | -33.23 | 10 | 543 | -21.42 | -19.14 | -20.65 | -33.23 | -23.61 |
| P2 off75 | 24.77 | -35.21 | 22 | 696 | 22.37 | -29.20 | 11 | 469 | 28.24 | -35.21 | 11 | 696 | -29.20 | -30.24 | -28.88 | -35.21 | -30.88 |

Falls found (TAIEX close, record high to trough): 2015-04-27→08-24 −25.70 (excluded, warm-up); 2020-01-14→03-19 −28.72; 2022-01-04→10-25 −31.63; 2024-07-11→2025-04-09 −28.69; 2026-10-06→11-20 −27.68.
Sub-periods are cut from one continuous run; base = last close before the period; drawdown peak and underwater clock restart in each period.

## P2 vs fixed-proportion lines (section 4 item 3)
Lines: R0 share 0–100% by 5%, rebalanced every month (no 5-point band), same costs.

| Period | P2 CAGR / MDD | R0+0050 at same MDD | R0+cash at same MDD | P2 minus higher line |
|---|---|---|---|---|
| Full | 24.58 / −34.23 | 19.02 | 21.88 | +2.69 |
| 2015-21 | 22.06 / −25.27 | 15.45 (shallower than whole line: shallowest point) | 18.77 | +3.28 |
| 2022-26 | 28.21 / −34.23 | 23.11 | 23.30 | +4.91 |

Full-period edge with other line constructions: 5-point band +3.04; cost-free monthly mix of two NAV curves +2.26. All pass the +1 test.

## US (CAGR/MDD, trades), from listing to 2026-12-17

| | R0 | P2 | P3 | P2: ≥10 shallower and ≤3 less? | P3? |
|---|---|---|---|---|---|
| QQQ | 12.44/−92.04, 64 | 12.10/−76.45, 87 | 12.08/−78.29, 64 | yes | yes |
| SPY | 14.42/−62.63, 60 | 11.84/−42.15, 73 | 12.43/−45.54, 60 | yes | yes |
| IWM | 7.91/−73.89, 66 | 6.78/−57.32, 82 | 4.22/−67.79, 67 | yes | no (6.10) |
| SMH | 12.41/−94.68, 82 | 11.07/−86.54, 114 | 10.00/−91.76, 83 | no (8.14) | no (2.92) |
| DIA | 9.39/−65.01, 68 | 7.56/−53.38, 77 | 5.75/−69.59, 69 | yes (11.63) | no (deeper) |

P2 4 of 5, P3 2 of 5. Financing by calendar days/365 instead of 1/252: changes ≤0.03 points.

## P2 on the gates I can check
1 pass (10.93 shallower; falls average 12.56 shallower, none deeper). 2 pass, thin (5.80 less, limit 6). 3 pass on this data. 4 US half passes 4/5. 5 pass: 5/5 neighbours (L40 only just: 6.99 less, limit 7); 9/9 yearly restarts shallower than R0 and above 0050. 6 pass: 673 days = R0's 673 (tie), 22 trade days. 2003-2014 not testable: data not supplied.

## Ambiguities, my reading, effect of the alternative
1. R0 is never defined. Read as S(200,2%) true→(100,0), false→(0,100). Reproduces the quoted 30.4/−45.2.
2. First purchase: decided at the 2015-01-05 close, filled 01-06 open. Buying at the 01-05 open: −0.1 CAGR for all, MDD same.
3. Monthly rebalance: checked at the first trading day's close, filled next open. Checked on the prior close and filled at that day's open: P2 24.68/−33.95; others ≤0.02. No rebalance: P2 24.67/−35.75, P1 24.82/−38.31.
4. Initial state of S when the average first exists (and price is inside the band): False. True gives identical results.
5. Fixed lines: "每月調回" vs the 5-point band; see above. Cash line in warm-up: scaled 0050 (x%); full 0050 changes ≤0.07 CAGR.
6. P9: 250-day high uses available history (requiring 250 days: identical). R0 false→true resets the cut; no reset: 26.24/−43.95 vs 25.81/−43.95.
7. P10: simple returns, ddof 1; first available value adopted at once. Log returns 17.87/−37.60; starting from E=1 identical; no hysteresis 16.84/−39.71.
8. Falls: peak = running record high; end = lowest close before a new record.
9. Sub-period drawdown/underwater restart per period (spec only says run on and cut).
10. Fractional shares, buys scaled to available cash. Whole shares not tested. The NT$20 minimum has no visible effect.
11. Trade days include monthly rebalances. A wait applies to any instrument held or wanted; a pending order is dropped if the target reverts before it fills.
12. US: cost of 2x = 1%/252 + previous day's dtb3/252; synthetic open = 2x the overnight move. Signals on adjusted close: SPY R0 15.39/−62.44, DIA R0 8.78/−69.28; P2 still 4/5.

## Things that smell in the spec
- No look-ahead found: signals use closes up to t, fills at t+1 open. One day later: R0 29.53/−45.40, P2 24.25/−34.49, but 2015-21 MDD worsens to −33.18 (P2) and −39.25 (P3, from −24.65), so the early shallow drawdowns depend on next-open fills in March 2020.
- P2's neighbours vary only the weights, never the 200 days or 2%. So gate 5 cannot detect a lucky moving average. I checked: n 150/175/225/250 give P2 22.79/−34.79, 22.43/−36.74, 22.11/−42.43, 21.19/−41.37; band 0/1/3% give 23.00/−38.08, 23.73/−33.34, 22.79/−33.93. 200/2% has the best CAGR for both R0 and P2. The P2-vs-R0 gap survives (MDD 9.8-11.5 shallower, CAGR 4.1-5.8 less).
- Restart test is weak: every start year shares the same worst drawdown (Oct-Nov 2026), so nine starts are close to one observation.
- In 2015-21 alone P2 gives up 7.48 points to R0, over the 6 limit, so the "pick on selection period only" rule would not pick P2. Among the versions I ran only P3 qualifies.
- Thin margins decide gates: P2 5.80 vs 6; MDD 10.93 vs 10; L40 6.99 vs 7; underwater a tie at 673. L40 could flip on a tiny implementation difference.
- Tolerance in section 6 (0.3 CAGR, 0.5 MDD) is wider than some of those margins.
- Gate 4's fixed 10 points is easy when R0 falls 92-95%, and says little about usefulness (P2 still loses 76% on QQQ, 87% on SMH).
- TAIEX is a price index: summer ex-dividends pull it below its average, a small bias to "false".
- Cash earns 0, which slightly penalises P2/P3 and the cash line.
- The four falls and all periods had been seen before; the spec says so itself.
