# TT-01 Base vs Candidate — direct A/B benchmark

**Collection status: COMPLETE**
**Functional parity: PASS**

- Measurements present: 320/320
- Valid complete measurements: 320/320
- Valid matched A/B comparisons: 160/160
- Base SHA: 95bb9f9b410936c8c9e6b946f543bb3a00e92faf
- Candidate SHA: 7b7243f0a6949306ee4e0ece2c7350bbe050ecbb
- Settings: Hash 32 MB; Threads 1; MultiPV 1; OwnBook false; fresh engine process and TT per trial.
- Odd repetitions use A then B; even repetitions use B then A.
- Search elapsed time is measured from UCI go depth to bestmove; process start and TT allocation are recorded separately.
- Positive time change means Candidate is slower; negative means faster.

## Paired aggregates

| Python | Position | Depth | Pairs | A mean s | A median s | A SD s | B mean s | B median s | B SD s | Mean Δ% | Median Δ% | t-based 95% CI | Bootstrap 95% CI |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3.11 | starting | 5 | 10/10 | 0.207 | 0.209 | 0.018 | 0.208 | 0.208 | 0.019 | 0.02 | 0.07 | [-1.21, 1.25] | [-1.10, 0.89] |
| 3.11 | starting | 6 | 10/10 | 0.563 | 0.568 | 0.117 | 0.560 | 0.560 | 0.121 | -0.64 | 0.06 | [-1.87, 0.58] | [-1.72, 0.28] |
| 3.11 | starting | 7 | 10/10 | 1.245 | 1.246 | 0.128 | 1.242 | 1.242 | 0.131 | -0.29 | -0.25 | [-0.68, 0.10] | [-0.62, 0.04] |
| 3.11 | starting | 8 | 10/10 | 3.025 | 3.019 | 0.018 | 3.019 | 3.018 | 0.009 | -0.18 | 0.01 | [-0.58, 0.22] | [-0.52, 0.13] |
| 3.11 | kiwipete | 5 | 10/10 | 10.359 | 10.413 | 2.407 | 10.479 | 10.613 | 2.371 | 1.37 | -0.47 | [-1.60, 4.33] | [-0.82, 3.99] |
| 3.11 | kiwipete | 6 | 10/10 | 21.705 | 21.823 | 3.109 | 21.757 | 22.028 | 3.165 | 0.23 | 0.24 | [-1.01, 1.46] | [-0.72, 1.28] |
| 3.11 | kiwipete | 7 | 10/10 | 70.960 | 70.962 | 22.923 | 70.957 | 71.000 | 22.893 | 0.01 | 0.23 | [-0.38, 0.41] | [-0.32, 0.32] |
| 3.11 | kiwipete | 8 | 10/10 | 142.555 | 142.651 | 28.592 | 143.234 | 142.604 | 29.505 | 0.38 | 0.23 | [-0.48, 1.24] | [-0.17, 1.20] |
| 3.12 | starting | 5 | 10/10 | 0.179 | 0.179 | 0.023 | 0.178 | 0.178 | 0.022 | -0.55 | -0.42 | [-1.51, 0.41] | [-1.34, 0.24] |
| 3.12 | starting | 6 | 10/10 | 0.650 | 0.650 | 0.004 | 0.651 | 0.649 | 0.006 | 0.22 | 0.01 | [-0.32, 0.75] | [-0.20, 0.68] |
| 3.12 | starting | 7 | 10/10 | 1.299 | 1.299 | 0.243 | 1.301 | 1.299 | 0.242 | 0.18 | -0.02 | [-0.46, 0.82] | [-0.25, 0.78] |
| 3.12 | starting | 8 | 10/10 | 3.497 | 3.513 | 1.059 | 3.505 | 3.550 | 1.076 | 0.11 | 0.37 | [-1.09, 1.30] | [-0.93, 1.01] |
| 3.12 | kiwipete | 5 | 10/10 | 9.489 | 9.505 | 3.060 | 9.506 | 9.530 | 3.108 | 0.04 | -0.05 | [-0.92, 1.00] | [-0.74, 0.84] |
| 3.12 | kiwipete | 6 | 10/10 | 21.107 | 21.117 | 6.829 | 21.064 | 21.025 | 6.795 | -0.17 | -0.04 | [-0.88, 0.55] | [-0.76, 0.40] |
| 3.12 | kiwipete | 7 | 10/10 | 61.102 | 60.928 | 4.593 | 61.083 | 60.861 | 4.606 | -0.03 | -0.10 | [-0.70, 0.64] | [-0.61, 0.47] |
| 3.12 | kiwipete | 8 | 10/10 | 130.392 | 130.999 | 9.728 | 130.345 | 130.419 | 9.537 | -0.02 | -0.03 | [-0.65, 0.60] | [-0.57, 0.46] |

## Functional parity

| Python | Position | Depth | Pairs | BestMove | Score | PV | Nodes | Env/order issues |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 3.11 | starting | 5 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/0 |
| 3.11 | starting | 6 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/0 |
| 3.11 | starting | 7 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/0 |
| 3.11 | starting | 8 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/0 |
| 3.11 | kiwipete | 5 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/0 |
| 3.11 | kiwipete | 6 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/0 |
| 3.11 | kiwipete | 7 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/0 |
| 3.11 | kiwipete | 8 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/0 |
| 3.12 | starting | 5 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/0 |
| 3.12 | starting | 6 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/0 |
| 3.12 | starting | 7 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/0 |
| 3.12 | starting | 8 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/0 |
| 3.12 | kiwipete | 5 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/0 |
| 3.12 | kiwipete | 6 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/0 |
| 3.12 | kiwipete | 7 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/0 |
| 3.12 | kiwipete | 8 | 10/10 | 10/10 | 10/10 | 10/10 | 10/10 | 0/0 |

## Each paired measurement

All pair-level raw values are also in pairs.csv and summary.json.

| Python | Position | Depth | Rep | Order | A time | B time | Δ% | Nodes A/B | BestMove | Score | PV | CPU / Runner |
|---|---|---:|---:|---|---:|---:|---:|---:|---|---|---|---|
| 3.11 | starting | 5 | 1 | A->B | 0.2252 | 0.2254 | 0.091 | 3591/3591 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009824 |
| 3.11 | starting | 5 | 2 | B->A | 0.2264 | 0.2262 | -0.115 | 3591/3591 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009824 |
| 3.11 | starting | 5 | 3 | A->B | 0.2230 | 0.2274 | 1.972 | 3591/3591 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009824 |
| 3.11 | starting | 5 | 4 | B->A | 0.2240 | 0.2241 | 0.044 | 3591/3591 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009824 |
| 3.11 | starting | 5 | 5 | A->B | 0.2225 | 0.2236 | 0.525 | 3591/3591 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009824 |
| 3.11 | starting | 5 | 6 | B->A | 0.1883 | 0.1924 | 2.164 | 3591/3591 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009825 |
| 3.11 | starting | 5 | 7 | A->B | 0.1890 | 0.1892 | 0.104 | 3591/3591 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009825 |
| 3.11 | starting | 5 | 8 | B->A | 0.1894 | 0.1893 | -0.027 | 3591/3591 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009825 |
| 3.11 | starting | 5 | 9 | A->B | 0.1900 | 0.1894 | -0.332 | 3591/3591 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009825 |
| 3.11 | starting | 5 | 10 | B->A | 0.1965 | 0.1882 | -4.205 | 3591/3591 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009825 |
| 3.11 | starting | 6 | 1 | A->B | 0.4489 | 0.4513 | 0.519 | 11982/11982 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009823 |
| 3.11 | starting | 6 | 2 | B->A | 0.4462 | 0.4417 | -1.017 | 11982/11982 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009823 |
| 3.11 | starting | 6 | 3 | A->B | 0.4445 | 0.4461 | 0.376 | 11982/11982 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009823 |
| 3.11 | starting | 6 | 4 | B->A | 0.4667 | 0.4490 | -3.796 | 11982/11982 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009823 |
| 3.11 | starting | 6 | 5 | A->B | 0.4566 | 0.4400 | -3.633 | 11982/11982 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009823 |
| 3.11 | starting | 6 | 6 | B->A | 0.6731 | 0.6780 | 0.729 | 11982/11982 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009826 |
| 3.11 | starting | 6 | 7 | A->B | 0.6762 | 0.6794 | 0.467 | 11982/11982 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009826 |
| 3.11 | starting | 6 | 8 | B->A | 0.6710 | 0.6693 | -0.254 | 11982/11982 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009826 |
| 3.11 | starting | 6 | 9 | A->B | 0.6688 | 0.6735 | 0.710 | 11982/11982 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009826 |
| 3.11 | starting | 6 | 10 | B->A | 0.6787 | 0.6751 | -0.538 | 11982/11982 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009826 |
| 3.11 | starting | 7 | 1 | A->B | 1.1348 | 1.1240 | -0.952 | 24482/24482 | = | = | = | Intel(R) Xeon(R) 6973P-C / GitHub Actions 1000009827 |
| 3.11 | starting | 7 | 2 | B->A | 1.1113 | 1.1124 | 0.097 | 24482/24482 | = | = | = | Intel(R) Xeon(R) 6973P-C / GitHub Actions 1000009827 |
| 3.11 | starting | 7 | 3 | A->B | 1.1335 | 1.1279 | -0.494 | 24482/24482 | = | = | = | Intel(R) Xeon(R) 6973P-C / GitHub Actions 1000009827 |
| 3.11 | starting | 7 | 4 | B->A | 1.1141 | 1.1123 | -0.168 | 24482/24482 | = | = | = | Intel(R) Xeon(R) 6973P-C / GitHub Actions 1000009827 |
| 3.11 | starting | 7 | 5 | A->B | 1.1258 | 1.1121 | -1.214 | 24482/24482 | = | = | = | Intel(R) Xeon(R) 6973P-C / GitHub Actions 1000009827 |
| 3.11 | starting | 7 | 6 | B->A | 1.3715 | 1.3692 | -0.167 | 24482/24482 | = | = | = | Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz / GitHub Actions 1000009828 |
| 3.11 | starting | 7 | 7 | A->B | 1.3744 | 1.3693 | -0.368 | 24482/24482 | = | = | = | Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz / GitHub Actions 1000009828 |
| 3.11 | starting | 7 | 8 | B->A | 1.3620 | 1.3726 | 0.778 | 24482/24482 | = | = | = | Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz / GitHub Actions 1000009828 |
| 3.11 | starting | 7 | 9 | A->B | 1.3633 | 1.3589 | -0.326 | 24482/24482 | = | = | = | Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz / GitHub Actions 1000009828 |
| 3.11 | starting | 7 | 10 | B->A | 1.3580 | 1.3564 | -0.115 | 24482/24482 | = | = | = | Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz / GitHub Actions 1000009828 |
| 3.11 | starting | 8 | 1 | A->B | 3.0535 | 3.0228 | -1.005 | 65137/65137 | = | = | = | Intel(R) Xeon(R) 6975P-C / GitHub Actions 1000009829 |
| 3.11 | starting | 8 | 2 | B->A | 3.0308 | 3.0123 | -0.611 | 65137/65137 | = | = | = | Intel(R) Xeon(R) 6975P-C / GitHub Actions 1000009829 |
| 3.11 | starting | 8 | 3 | A->B | 3.0268 | 3.0177 | -0.302 | 65137/65137 | = | = | = | Intel(R) Xeon(R) 6975P-C / GitHub Actions 1000009829 |
| 3.11 | starting | 8 | 4 | B->A | 3.0054 | 3.0106 | 0.174 | 65137/65137 | = | = | = | Intel(R) Xeon(R) 6975P-C / GitHub Actions 1000009829 |
| 3.11 | starting | 8 | 5 | A->B | 3.0167 | 3.0244 | 0.257 | 65137/65137 | = | = | = | Intel(R) Xeon(R) 6975P-C / GitHub Actions 1000009829 |
| 3.11 | starting | 8 | 6 | B->A | 3.0583 | 3.0255 | -1.073 | 65137/65137 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009830 |
| 3.11 | starting | 8 | 7 | A->B | 3.0173 | 3.0189 | 0.053 | 65137/65137 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009830 |
| 3.11 | starting | 8 | 8 | B->A | 3.0198 | 3.0374 | 0.584 | 65137/65137 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009830 |
| 3.11 | starting | 8 | 9 | A->B | 3.0046 | 3.0089 | 0.141 | 65137/65137 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009830 |
| 3.11 | starting | 8 | 10 | B->A | 3.0121 | 3.0114 | -0.024 | 65137/65137 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009830 |
| 3.11 | kiwipete | 5 | 1 | A->B | 8.1322 | 8.0255 | -1.312 | 126713/126713 | = | = | = | Intel(R) Xeon(R) 6973P-C / GitHub Actions 1000009831 |
| 3.11 | kiwipete | 5 | 2 | B->A | 7.9030 | 8.2516 | 4.412 | 126713/126713 | = | = | = | Intel(R) Xeon(R) 6973P-C / GitHub Actions 1000009831 |
| 3.11 | kiwipete | 5 | 3 | A->B | 7.8834 | 8.7119 | 10.509 | 126713/126713 | = | = | = | Intel(R) Xeon(R) 6973P-C / GitHub Actions 1000009831 |
| 3.11 | kiwipete | 5 | 4 | B->A | 8.2039 | 8.2492 | 0.552 | 126713/126713 | = | = | = | Intel(R) Xeon(R) 6973P-C / GitHub Actions 1000009831 |
| 3.11 | kiwipete | 5 | 5 | A->B | 8.2724 | 7.9847 | -3.478 | 126713/126713 | = | = | = | Intel(R) Xeon(R) 6973P-C / GitHub Actions 1000009831 |
| 3.11 | kiwipete | 5 | 6 | B->A | 12.6676 | 12.5748 | -0.733 | 126713/126713 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009832 |
| 3.11 | kiwipete | 5 | 7 | A->B | 12.6988 | 12.6523 | -0.366 | 126713/126713 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009832 |
| 3.11 | kiwipete | 5 | 8 | B->A | 12.6802 | 12.6080 | -0.569 | 126713/126713 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009832 |
| 3.11 | kiwipete | 5 | 9 | A->B | 12.5944 | 12.5137 | -0.641 | 126713/126713 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009832 |
| 3.11 | kiwipete | 5 | 10 | B->A | 12.5535 | 13.2159 | 5.276 | 126713/126713 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009832 |
| 3.11 | kiwipete | 6 | 1 | A->B | 24.6812 | 24.9471 | 1.077 | 280623/280623 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009833 |
| 3.11 | kiwipete | 6 | 2 | B->A | 24.6323 | 24.6588 | 0.108 | 280623/280623 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009833 |
| 3.11 | kiwipete | 6 | 3 | A->B | 24.6276 | 24.6919 | 0.261 | 280623/280623 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009833 |
| 3.11 | kiwipete | 6 | 4 | B->A | 24.6994 | 24.7716 | 0.293 | 280623/280623 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009833 |
| 3.11 | kiwipete | 6 | 5 | A->B | 24.6220 | 24.6745 | 0.213 | 280623/280623 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009833 |
| 3.11 | kiwipete | 6 | 6 | B->A | 19.0235 | 18.6109 | -2.169 | 280623/280623 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009834 |
| 3.11 | kiwipete | 6 | 7 | A->B | 18.6516 | 19.3969 | 3.996 | 280623/280623 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009834 |
| 3.11 | kiwipete | 6 | 8 | B->A | 18.6697 | 18.5853 | -0.452 | 280623/280623 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009834 |
| 3.11 | kiwipete | 6 | 9 | A->B | 18.6518 | 18.8373 | 0.995 | 280623/280623 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009834 |
| 3.11 | kiwipete | 6 | 10 | B->A | 18.7868 | 18.3989 | -2.065 | 280623/280623 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009834 |
| 3.11 | kiwipete | 7 | 1 | A->B | 93.0292 | 92.4884 | -0.581 | 936199/936199 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009835 |
| 3.11 | kiwipete | 7 | 2 | B->A | 92.2482 | 92.7951 | 0.593 | 936199/936199 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009835 |
| 3.11 | kiwipete | 7 | 3 | A->B | 92.4836 | 92.7027 | 0.237 | 936199/936199 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009835 |
| 3.11 | kiwipete | 7 | 4 | B->A | 92.6131 | 92.8247 | 0.229 | 936199/936199 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009835 |
| 3.11 | kiwipete | 7 | 5 | A->B | 93.1511 | 92.5660 | -0.628 | 936199/936199 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009835 |
| 3.11 | kiwipete | 7 | 6 | B->A | 49.6751 | 49.5108 | -0.331 | 936199/936199 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009836 |
| 3.11 | kiwipete | 7 | 7 | A->B | 48.8751 | 49.1447 | 0.552 | 936199/936199 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009836 |
| 3.11 | kiwipete | 7 | 8 | B->A | 49.3615 | 48.9460 | -0.842 | 936199/936199 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009836 |
| 3.11 | kiwipete | 7 | 9 | A->B | 49.0119 | 49.2993 | 0.586 | 936199/936199 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009836 |
| 3.11 | kiwipete | 7 | 10 | B->A | 49.1527 | 49.2955 | 0.291 | 936199/936199 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009836 |
| 3.11 | kiwipete | 8 | 1 | A->B | 116.1209 | 115.4209 | -0.603 | 1721498/1721498 | = | = | = | Intel(R) Xeon(R) 6975P-C / GitHub Actions 1000009837 |
| 3.11 | kiwipete | 8 | 2 | B->A | 116.4470 | 116.0737 | -0.321 | 1721498/1721498 | = | = | = | Intel(R) Xeon(R) 6975P-C / GitHub Actions 1000009837 |
| 3.11 | kiwipete | 8 | 3 | A->B | 114.5227 | 115.1075 | 0.511 | 1721498/1721498 | = | = | = | Intel(R) Xeon(R) 6975P-C / GitHub Actions 1000009837 |
| 3.11 | kiwipete | 8 | 4 | B->A | 115.2390 | 114.6061 | -0.549 | 1721498/1721498 | = | = | = | Intel(R) Xeon(R) 6975P-C / GitHub Actions 1000009837 |
| 3.11 | kiwipete | 8 | 5 | A->B | 114.8605 | 115.2313 | 0.323 | 1721498/1721498 | = | = | = | Intel(R) Xeon(R) 6975P-C / GitHub Actions 1000009837 |
| 3.11 | kiwipete | 8 | 6 | B->A | 170.3842 | 171.2744 | 0.522 | 1721498/1721498 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009838 |
| 3.11 | kiwipete | 8 | 7 | A->B | 168.8557 | 169.1352 | 0.166 | 1721498/1721498 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009838 |
| 3.11 | kiwipete | 8 | 8 | B->A | 169.6544 | 170.1587 | 0.297 | 1721498/1721498 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009838 |
| 3.11 | kiwipete | 8 | 9 | A->B | 169.2480 | 175.3328 | 3.595 | 1721498/1721498 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009838 |
| 3.11 | kiwipete | 8 | 10 | B->A | 170.2143 | 169.9977 | -0.127 | 1721498/1721498 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009838 |
| 3.12 | starting | 5 | 1 | A->B | 0.1596 | 0.1579 | -1.060 | 3591/3591 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009839 |
| 3.12 | starting | 5 | 2 | B->A | 0.1582 | 0.1559 | -1.464 | 3591/3591 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009839 |
| 3.12 | starting | 5 | 3 | A->B | 0.1570 | 0.1586 | 1.002 | 3591/3591 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009839 |
| 3.12 | starting | 5 | 4 | B->A | 0.1572 | 0.1575 | 0.172 | 3591/3591 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009839 |
| 3.12 | starting | 5 | 5 | A->B | 0.1575 | 0.1566 | -0.601 | 3591/3591 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009839 |
| 3.12 | starting | 5 | 6 | B->A | 0.2041 | 0.1985 | -2.721 | 3591/3591 | = | = | = | Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz / GitHub Actions 1000009840 |
| 3.12 | starting | 5 | 7 | A->B | 0.2004 | 0.2036 | 1.613 | 3591/3591 | = | = | = | Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz / GitHub Actions 1000009840 |
| 3.12 | starting | 5 | 8 | B->A | 0.1983 | 0.1978 | -0.231 | 3591/3591 | = | = | = | Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz / GitHub Actions 1000009840 |
| 3.12 | starting | 5 | 9 | A->B | 0.2024 | 0.1981 | -2.141 | 3591/3591 | = | = | = | Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz / GitHub Actions 1000009840 |
| 3.12 | starting | 5 | 10 | B->A | 0.1983 | 0.1981 | -0.094 | 3591/3591 | = | = | = | Intel(R) Xeon(R) Platinum 8370C CPU @ 2.80GHz / GitHub Actions 1000009840 |
| 3.12 | starting | 6 | 1 | A->B | 0.6543 | 0.6531 | -0.178 | 11982/11982 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009841 |
| 3.12 | starting | 6 | 2 | B->A | 0.6525 | 0.6619 | 1.433 | 11982/11982 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009841 |
| 3.12 | starting | 6 | 3 | A->B | 0.6550 | 0.6583 | 0.499 | 11982/11982 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009841 |
| 3.12 | starting | 6 | 4 | B->A | 0.6530 | 0.6492 | -0.587 | 11982/11982 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009841 |
| 3.12 | starting | 6 | 5 | A->B | 0.6525 | 0.6480 | -0.686 | 11982/11982 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009841 |
| 3.12 | starting | 6 | 6 | B->A | 0.6481 | 0.6570 | 1.387 | 11982/11982 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009842 |
| 3.12 | starting | 6 | 7 | A->B | 0.6480 | 0.6465 | -0.224 | 11982/11982 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009842 |
| 3.12 | starting | 6 | 8 | B->A | 0.6439 | 0.6470 | 0.483 | 11982/11982 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009842 |
| 3.12 | starting | 6 | 9 | A->B | 0.6454 | 0.6442 | -0.179 | 11982/11982 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009842 |
| 3.12 | starting | 6 | 10 | B->A | 0.6481 | 0.6495 | 0.202 | 11982/11982 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009842 |
| 3.12 | starting | 7 | 1 | A->B | 1.0764 | 1.0720 | -0.407 | 24482/24482 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009843 |
| 3.12 | starting | 7 | 2 | B->A | 1.0684 | 1.0666 | -0.164 | 24482/24482 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009843 |
| 3.12 | starting | 7 | 3 | A->B | 1.0787 | 1.0726 | -0.567 | 24482/24482 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009843 |
| 3.12 | starting | 7 | 4 | B->A | 1.0491 | 1.0752 | 2.492 | 24482/24482 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009843 |
| 3.12 | starting | 7 | 5 | A->B | 1.0697 | 1.0712 | 0.138 | 24482/24482 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009843 |
| 3.12 | starting | 7 | 6 | B->A | 1.5348 | 1.5305 | -0.283 | 24482/24482 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009845 |
| 3.12 | starting | 7 | 7 | A->B | 1.5304 | 1.5236 | -0.444 | 24482/24482 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009845 |
| 3.12 | starting | 7 | 8 | B->A | 1.5311 | 1.5332 | 0.134 | 24482/24482 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009845 |
| 3.12 | starting | 7 | 9 | A->B | 1.5187 | 1.5299 | 0.734 | 24482/24482 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009845 |
| 3.12 | starting | 7 | 10 | B->A | 1.5301 | 1.5326 | 0.163 | 24482/24482 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009845 |
| 3.12 | starting | 8 | 1 | A->B | 2.4731 | 2.3867 | -3.493 | 65137/65137 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009846 |
| 3.12 | starting | 8 | 2 | B->A | 2.4485 | 2.4423 | -0.256 | 65137/65137 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009846 |
| 3.12 | starting | 8 | 3 | A->B | 2.4977 | 2.5434 | 1.830 | 65137/65137 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009846 |
| 3.12 | starting | 8 | 4 | B->A | 2.4941 | 2.4555 | -1.548 | 65137/65137 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009846 |
| 3.12 | starting | 8 | 5 | A->B | 2.5501 | 2.6023 | 2.047 | 65137/65137 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009846 |
| 3.12 | starting | 8 | 6 | B->A | 4.5152 | 4.5429 | 0.613 | 65137/65137 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009847 |
| 3.12 | starting | 8 | 7 | A->B | 4.4924 | 4.4977 | 0.118 | 65137/65137 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009847 |
| 3.12 | starting | 8 | 8 | B->A | 4.4753 | 4.5389 | 1.422 | 65137/65137 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009847 |
| 3.12 | starting | 8 | 9 | A->B | 4.4903 | 4.5226 | 0.718 | 65137/65137 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009847 |
| 3.12 | starting | 8 | 10 | B->A | 4.5357 | 4.5189 | -0.372 | 65137/65137 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009847 |
| 3.12 | kiwipete | 5 | 1 | A->B | 12.4031 | 12.5734 | 1.373 | 126713/126713 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009849 |
| 3.12 | kiwipete | 5 | 2 | B->A | 12.4025 | 12.4047 | 0.018 | 126713/126713 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009849 |
| 3.12 | kiwipete | 5 | 3 | A->B | 12.3955 | 12.4534 | 0.467 | 126713/126713 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009849 |
| 3.12 | kiwipete | 5 | 4 | B->A | 12.3904 | 12.3755 | -0.120 | 126713/126713 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009849 |
| 3.12 | kiwipete | 5 | 5 | A->B | 12.3673 | 12.4615 | 0.761 | 126713/126713 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009849 |
| 3.12 | kiwipete | 5 | 6 | B->A | 6.6226 | 6.5375 | -1.284 | 126713/126713 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009850 |
| 3.12 | kiwipete | 5 | 7 | A->B | 6.5278 | 6.5169 | -0.167 | 126713/126713 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009850 |
| 3.12 | kiwipete | 5 | 8 | B->A | 6.5243 | 6.6842 | 2.451 | 126713/126713 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009850 |
| 3.12 | kiwipete | 5 | 9 | A->B | 6.6420 | 6.4912 | -2.270 | 126713/126713 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009850 |
| 3.12 | kiwipete | 5 | 10 | B->A | 6.6126 | 6.5583 | -0.820 | 126713/126713 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009850 |
| 3.12 | kiwipete | 6 | 1 | A->B | 14.5699 | 14.7617 | 1.316 | 280623/280623 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009851 |
| 3.12 | kiwipete | 6 | 2 | B->A | 14.6290 | 14.6385 | 0.065 | 280623/280623 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009851 |
| 3.12 | kiwipete | 6 | 3 | A->B | 14.5066 | 14.5660 | 0.410 | 280623/280623 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009851 |
| 3.12 | kiwipete | 6 | 4 | B->A | 14.8323 | 14.5421 | -1.956 | 280623/280623 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009851 |
| 3.12 | kiwipete | 6 | 5 | A->B | 14.6101 | 14.5880 | -0.151 | 280623/280623 | = | = | = | AMD EPYC 9V45 96-Core Processor / GitHub Actions 1000009851 |
| 3.12 | kiwipete | 6 | 6 | B->A | 27.6791 | 27.8457 | 0.602 | 280623/280623 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009852 |
| 3.12 | kiwipete | 6 | 7 | A->B | 27.4011 | 27.5953 | 0.709 | 280623/280623 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009852 |
| 3.12 | kiwipete | 6 | 8 | B->A | 27.4356 | 27.3172 | -0.431 | 280623/280623 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009852 |
| 3.12 | kiwipete | 6 | 9 | A->B | 27.8387 | 27.4981 | -1.223 | 280623/280623 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009852 |
| 3.12 | kiwipete | 6 | 10 | B->A | 27.5640 | 27.2884 | -1.000 | 280623/280623 | = | = | = | AMD EPYC 7763 64-Core Processor / GitHub Actions 1000009852 |
| 3.12 | kiwipete | 7 | 1 | A->B | 56.9291 | 56.6680 | -0.459 | 936199/936199 | = | = | = | Intel(R) Xeon(R) 6975P-C / GitHub Actions 1000009853 |
| 3.12 | kiwipete | 7 | 2 | B->A | 56.7376 | 56.7163 | -0.038 | 936199/936199 | = | = | = | Intel(R) Xeon(R) 6975P-C / GitHub Actions 1000009853 |
| 3.12 | kiwipete | 7 | 3 | A->B | 56.5943 | 56.9652 | 0.655 | 936199/936199 | = | = | = | Intel(R) Xeon(R) 6975P-C / GitHub Actions 1000009853 |
| 3.12 | kiwipete | 7 | 4 | B->A | 56.7724 | 56.6639 | -0.191 | 936199/936199 | = | = | = | Intel(R) Xeon(R) 6975P-C / GitHub Actions 1000009853 |
| 3.12 | kiwipete | 7 | 5 | A->B | 56.7411 | 56.6437 | -0.172 | 936199/936199 | = | = | = | Intel(R) Xeon(R) 6975P-C / GitHub Actions 1000009853 |
| 3.12 | kiwipete | 7 | 6 | B->A | 65.5801 | 66.2655 | 1.045 | 936199/936199 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009854 |
| 3.12 | kiwipete | 7 | 7 | A->B | 65.2926 | 65.7888 | 0.760 | 936199/936199 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009854 |
| 3.12 | kiwipete | 7 | 8 | B->A | 64.9259 | 65.4572 | 0.818 | 936199/936199 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009854 |
| 3.12 | kiwipete | 7 | 9 | A->B | 66.1418 | 64.7565 | -2.094 | 936199/936199 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009854 |
| 3.12 | kiwipete | 7 | 10 | B->A | 65.3086 | 64.9026 | -0.622 | 936199/936199 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009854 |
| 3.12 | kiwipete | 8 | 1 | A->B | 139.8846 | 139.4755 | -0.292 | 1721498/1721498 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009855 |
| 3.12 | kiwipete | 8 | 2 | B->A | 139.5500 | 139.6108 | 0.044 | 1721498/1721498 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009855 |
| 3.12 | kiwipete | 8 | 3 | A->B | 139.4452 | 138.7417 | -0.504 | 1721498/1721498 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009855 |
| 3.12 | kiwipete | 8 | 4 | B->A | 139.9336 | 139.3789 | -0.396 | 1721498/1721498 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009855 |
| 3.12 | kiwipete | 8 | 5 | A->B | 139.1909 | 139.6664 | 0.342 | 1721498/1721498 | = | = | = | INTEL(R) XEON(R) PLATINUM 8573C / GitHub Actions 1000009855 |
| 3.12 | kiwipete | 8 | 6 | B->A | 122.8062 | 120.4543 | -1.915 | 1721498/1721498 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009856 |
| 3.12 | kiwipete | 8 | 7 | A->B | 120.7191 | 122.0565 | 1.108 | 1721498/1721498 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009856 |
| 3.12 | kiwipete | 8 | 8 | B->A | 121.0511 | 121.5535 | 0.415 | 1721498/1721498 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009856 |
| 3.12 | kiwipete | 8 | 9 | A->B | 120.5504 | 120.4150 | -0.112 | 1721498/1721498 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009856 |
| 3.12 | kiwipete | 8 | 10 | B->A | 120.7926 | 122.0972 | 1.080 | 1721498/1721498 | = | = | = | AMD EPYC 9V74 80-Core Processor / GitHub Actions 1000009856 |

## Environment limitations

- A/B runner or CPU mismatched pairs: 0. Pair results are calculated only when both members share one shard and runner.
- Hosted runner CPU models vary between shards, so absolute times from different runners are not directly comparable.
- This run does not record CPU load average, CPU temperature, or thermal-throttling counters. Thermal/load effects cannot be quantified or ruled out.
- Order was alternated by repetition and verified from raw records; see pair-level data.
- Runner-stratified paired means are included in summary.json; the pairs.csv file identifies the runner and CPU for every pair.
- The t and bootstrap intervals resample individual pairs and are not cluster-adjusted for runner-level variation. With only two runner shards per ten-pair cell, host-cluster uncertainty remains under-sampled.
- Confidence intervals are descriptive for the sampled paired differences; they do not prove causality or an Elo/playing-strength change.
- No improvement or regression is declared merely from small percentage differences. Intervals crossing zero do not resolve the direction.
- Missing, timed-out, or invalid samples are not imputed.

## Validation errors

- None detected in collected shards.
