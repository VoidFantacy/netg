# E260 paper assets

English figures and LaTeX tables for the four multimodal datasets and the seven-dataset systems study. Main comparisons use **Ours** for single-stage GT10+Greedy64, **Ours-Route** for GT10, and **Ours-B32** for GT10+B32.

## Figures

Each entry includes a vector PDF and a 300 dpi PNG. Use the PDF at double-column `\textwidth`.

| Figure | Caption |
| --- | --- |
| `fig1_main_multimodal_k1` | Recall@1 and throughput on the four multimodal datasets. Axes show the shared measured recall region within the fixed target band. Markers denote measured Pareto points. |
| `fig2_main_multimodal_k100` | Recall@100 and throughput on the same datasets. Ours uses the same K100-trained table at both evaluation values of K. |
| `fig3_ablation_2x2_gate` | Transfer of residual completion to GATE. Steps give the fastest measured configuration satisfying each recall threshold. |
| `fig4_sensitivity_B_Ntrain` | Throughput at fixed recall as the per-hub capacity or training set size varies. The training-scale sweep uses a fixed capacity of 64. Full denotes the dataset's training count in Table 1. |
| `fig5_latency_and_gate` | Mixed64 online latency at K=100 and L=200, and Greedy64 fit/calibration activation by matched-cost recall gain. Table 5 reports latency for both K values. |
| `fig6_hnsw_plugin` | Routing and completion on the frozen HNSW graph. The SRC tables are compiled from HNSW teacher omissions. |

## LaTeX tables

Load `booktabs` and use `\input{paper_assets_20261208/tables/tab1_datasets.tex}` or the corresponding filename. Each fragment is a complete `table*` with a caption and label.

| File | Evidence |
| --- | --- |
| `tab1_datasets.tex` | Dataset and query-role metadata exported to the E260 dataset CSV |
| `tab2_main_multimodal.tex` | E255 and E256 baselines, E257 and E260 paired Ours and Ours-Route curves |
| `tab3_roargraph_tradeoff.tex` | E256 rebuild receipts, E260 verified cached update costs, and matched QPS |
| `tab4_ablations.tex` | E257 compiler coverage, held-out duplicate postings and rescues, and GATE transfer |
| `tab5_overhead_and_gate.tex` | E258 footprint, split timings, activation and all fixed targets |
| `tab6_hnsw_plugin.tex` | E259 native HNSW and frozen-graph plugin targets |

## Data and regeneration

- [E260 report](../entry_method_exploration/20261208_e260_paper_assets_v1/report.md)
- [Four-dataset Greedy64 point CSV](../entry_method_exploration/20261208_e260_paper_assets_v1/analysis/greedy64_multimodal_all4.csv)
- [CSV source hashes, recall windows and matched points](../entry_method_exploration/20261208_e260_paper_assets_v1/analysis/asset_generation.json)
- [Delivery validation](../entry_method_exploration/20261208_e260_paper_assets_v1/delivery.json)

Run from the repository root.

```bash
.venv_cpu/bin/python -B paper_assets_20261208/build_assets.py
```

The script checks SHA-256 and file sizes against the E255–E260 seals. Throughput is the arithmetic mean of two complete CPU15 single-thread repetitions. Fixed targets use integer hits and the fastest measured qualifying budget. The main curves join measured Pareto points. Gate ablation steps describe the discrete qualifying choices.
