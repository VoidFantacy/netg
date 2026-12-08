# ACSG paper assets v2

Eight figures in vector PDF and 300 dpi PNG, plus six English LaTeX tables. Use the vector figures at double-column width. Load `booktabs` before including the tables.

## Regeneration

```bash
python -B paper_assets_20261208_v2/build_assets_v2.py
```

The builder reads all 33 analysis CSVs sealed by E255–E261 and verifies SHA-256 and recorded file sizes where present. RoarGraph and LAION JSON metadata copies are verified against their original seals. LAION routing storage is computed from the published byte counts, whose file identities are checked against the sealed formal freeze. Generation performs no retrieval, training, or benchmark runs.

## Figures

| Caption | Files |
| --- | --- |
| Four cross-modal datasets at Recall@1. | [PDF](figures/fig1_main_4datasets_k1.pdf) / [PNG](figures/fig1_main_4datasets_k1.png) |
| Four cross-modal datasets at Recall@100. | [PDF](figures/fig2_main_4datasets_k100.pdf) / [PNG](figures/fig2_main_4datasets_k100.png) |
| Five cross-modal datasets at Recall@1. | [PDF](figures/fig1b_main_5datasets_k1.pdf) / [PNG](figures/fig1b_main_5datasets_k1.png) |
| Five cross-modal datasets at Recall@100. | [PDF](figures/fig2b_main_5datasets_k100.pdf) / [PNG](figures/fig2b_main_5datasets_k100.png) |
| Full-training completion on GATE and GT10 routes for WebVid 2.5M and COCO. | [PDF](figures/fig3_ablation_2x2_gate.pdf) / [PNG](figures/fig3_ablation_2x2_gate.png) |
| Capacity and training-size sensitivity at fixed recall. | [PDF](figures/fig4_sensitivity_B_Ntrain.pdf) / [PNG](figures/fig4_sensitivity_B_Ntrain.png) |
| Independent latency profiling and SRC decisions on eight datasets. | [PDF](figures/fig5_latency_and_gate_8datasets.pdf) / [PNG](figures/fig5_latency_and_gate_8datasets.png) |
| Routing and SRC extensions on three frozen HNSW graphs. | [PDF](figures/fig6_hnsw_plugin_3datasets.pdf) / [PNG](figures/fig6_hnsw_plugin_3datasets.png) |

## Tables

- [Dataset specifications](tables/tab1_datasets.tex)
- [Main multimodal comparisons](tables/tab2_main_multimodal.tex)
- [RoarGraph update and throughput tradeoffs](tables/tab3_roargraph_tradeoff.tex)
- [Compilation, cross-router, and module ablations](tables/tab4_ablations.tex)
- [Overhead and switch outcomes](tables/tab5_overhead_and_gate.tex)
- [Frozen HNSW transfer](tables/tab6_hnsw_plugin.tex)

## Comparison protocol

Ours selects SRC ON/OFF via disjoint 80/20 training calibration and refits Greedy64 on the full legal training split when enabled, matching RoarGraph's training budget.
The training-only E258/E261 rule enables SRC on WebVid 2.5M, COCO, Flickr30k and disables it on LAION-2M, Yandex first10M, Deep10M, BIGANN-SIFT10M, GIST1M. The enabled refits use 24,192 queries for WebVid 2.5M and 20,096 each for COCO and Flickr30k. COCO's switch was calibrated within the original 16,000-query training cohort. Its full refit includes 4,096 additional training queries held apart from the formal test window by source group and exact query identity, as in RoarGraph. The held-out test rows are used for evaluation only.

Figures 1, 1b, 2, and 2b draw the enabled Ours frontier from the full measured L grid in E260 `greedy64_multimodal_all4.csv` (E257 measurements for WebVid 2.5M and COCO, E260 for Flickr30k). The other curves project the fastest measured configurations at all sealed recall targets. Disabled Ours uses Ours-Route (GT10) from E255/E261. Baselines use E255/E256/E261. Axes show the E255 target bands and the upper eight frozen targets for LAION-2M. Figure 3 uses the contemporaneous full-training E257 GATE and GT10 route ablation. Figure 6 uses the full E259/E261 native grids. Markers show achieved recall, and lines guide the eye between measured points.

Table 2 retains the E255 representative targets and uses the first reported E261 target for each K on LAION-2M. Enabled Ours uses the fastest measured point from the full Greedy64 grid at each target. Table 3 uses the same targets and reports full-training refit costs for enabled Ours alongside the fit cost of the switch diagnostic. Table 4 compares the enabled refit with its paired routing control in panel C.

Table 5 retains the fit-only switch diagnostic. It reaches 144/147 fixed targets and improves QPS over routing alone at 43/147 (29.3%). Figure 5 and Table 5 use the independent E258 Two-Stage profiles and E261 Greedy64 profiles for the stage breakdown. Reported QPS uses two complete single-thread query repetitions.

## Verified sources

<details>
<summary>SHA-256 of each input</summary>

- E255 [analysis/index_overhead.csv](../entry_method_exploration/20261207_e255_paper_main_baselines_v1/analysis/index_overhead.csv) c0264d2b961464f229378e06f30d2e1b3280aae88da1edcb428a0f953ea3d99f
- E255 [analysis/unified_points.csv](../entry_method_exploration/20261207_e255_paper_main_baselines_v1/analysis/unified_points.csv) 69d8282a3d1ba5969fdc33510ecc1b36ee9d9a4c137700d438e265b81cea3e4f
- E255 [analysis/unified_targets.csv](../entry_method_exploration/20261207_e255_paper_main_baselines_v1/analysis/unified_targets.csv) fa718e213805d9e780211e094159d9b13300b4b89ca927c5fe842e838979d398
- E256 [analysis/roargraph_overhead.csv](../entry_method_exploration/20261207_e256_roargraph_baseline_v1/analysis/roargraph_overhead.csv) 4a0f45f15baf271ae60eae6ad530d3187efe4fc2121cf9c3e7755be20e44dc49
- E256 [analysis/roargraph_points.csv](../entry_method_exploration/20261207_e256_roargraph_baseline_v1/analysis/roargraph_points.csv) 68234af39e8fc389a3bb3e210be9d47b9fec73b632e3a19edc8682863deaefec
- E256 [analysis/roargraph_vs_e255_targets.csv](../entry_method_exploration/20261207_e256_roargraph_baseline_v1/analysis/roargraph_vs_e255_targets.csv) c998e17f506e69d8038bfe156663ef884497da49b92043afe0ff08492e41deb8
- E256 [configs/paper_sources/coco/build_inputs.json](../entry_method_exploration/20261207_e256_roargraph_baseline_v1/configs/paper_sources/coco/build_inputs.json) 7c6f5e291c700618294851872f817fdff9c320400517f3a8440bf5b56b8ce7c4
- E256 [configs/paper_sources/flickr30k/build_inputs.json](../entry_method_exploration/20261207_e256_roargraph_baseline_v1/configs/paper_sources/flickr30k/build_inputs.json) c19e5320e547c2c766c81963919fd5420ceac00dc791a25abd6330d42b6e4453
- E256 [configs/paper_sources/webvid2_5m_light_v1/build_inputs.json](../entry_method_exploration/20261207_e256_roargraph_baseline_v1/configs/paper_sources/webvid2_5m_light_v1/build_inputs.json) bd52ef1c4e663db32916d883a167aac9374790eb06308fe3d73e4ea3cc4df7aa
- E257 [analysis/ablation_compiler_mechanism.csv](../entry_method_exploration/20261208_e257_core_ablations_v1/analysis/ablation_compiler_mechanism.csv) 9eeff974cb96065cb9a274a234d9b1d5c7785697b767c6b8cce9564d2bb2db46
- E257 [analysis/ablation_compiler_points.csv](../entry_method_exploration/20261208_e257_core_ablations_v1/analysis/ablation_compiler_points.csv) 5621d7274b0692303865fa66119b2d737250cc6a471416a21b45a695ac92be46
- E257 [analysis/ablation_compiler_targets.csv](../entry_method_exploration/20261208_e257_core_ablations_v1/analysis/ablation_compiler_targets.csv) bce9ea6c8b15a6f3bb563f48baf6d29154bae2bf998f5cb56aa458049d7cfec7
- E257 [analysis/ablation_gate_plugin_points.csv](../entry_method_exploration/20261208_e257_core_ablations_v1/analysis/ablation_gate_plugin_points.csv) e904f597427e0eeb7c7c5b5eda69c7afb11efdcc6ab2a8a22d11c031c3845214
- E257 [analysis/ablation_gate_plugin_targets.csv](../entry_method_exploration/20261208_e257_core_ablations_v1/analysis/ablation_gate_plugin_targets.csv) fc804fab80f6231f276749373836080c8a1553624397706f68e740769c69278b
- E258 [analysis/auto_gated_targets_110.csv](../entry_method_exploration/20261208_e258_sensitivity_overhead_gate_v1/analysis/auto_gated_targets_110.csv) 656c1046e10900545ee4e171ad8c25a110b0fe80ff9e7972db0f462a06f44e46
- E258 [analysis/offline_gate_7datasets.csv](../entry_method_exploration/20261208_e258_sensitivity_overhead_gate_v1/analysis/offline_gate_7datasets.csv) 1349ec0ddb0eba629fc887ffc01d69c00e31d0b8b4a58b041968ee3938fa54f8
- E258 [analysis/offline_gate_calibration_points.csv](../entry_method_exploration/20261208_e258_sensitivity_overhead_gate_v1/analysis/offline_gate_calibration_points.csv) 7c47161dde25bc42e1b4956017fde42537d82874ebf4e0543b7f927a9fa5ab94
- E258 [analysis/overhead_7datasets.csv](../entry_method_exploration/20261208_e258_sensitivity_overhead_gate_v1/analysis/overhead_7datasets.csv) 6acffc96ab647f119064bbe5428dd10c3a248664d660c018c84fa2c76ba0cd44
- E258 [analysis/sensitivity_B_points.csv](../entry_method_exploration/20261208_e258_sensitivity_overhead_gate_v1/analysis/sensitivity_B_points.csv) 1434cded9f0cad1bec058c7437eac7ec604db59078d354bead2f70805247e96e
- E258 [analysis/sensitivity_B_targets.csv](../entry_method_exploration/20261208_e258_sensitivity_overhead_gate_v1/analysis/sensitivity_B_targets.csv) a59478d64cc298535213d383d4a472903dec163f470474f2aabe8a7c919629f1
- E258 [analysis/sensitivity_Ntrain_points.csv](../entry_method_exploration/20261208_e258_sensitivity_overhead_gate_v1/analysis/sensitivity_Ntrain_points.csv) db67ab1cc8e5ff334b7aca56b9a957714d1a956e2ba241e27c4df08c41f3d997
- E258 [analysis/sensitivity_Ntrain_targets.csv](../entry_method_exploration/20261208_e258_sensitivity_overhead_gate_v1/analysis/sensitivity_Ntrain_targets.csv) 939cdf1683130893e879c99f3c7f44bd34da74e58049ecf465fef7aa493f6b38
- E258 [analysis/stage_latency_breakdown.csv](../entry_method_exploration/20261208_e258_sensitivity_overhead_gate_v1/analysis/stage_latency_breakdown.csv) 4232720215b0a4ec634be2c73ba4a736137d1204587440c1476a2f6ec06cb713
- E258 [gate_freeze.json](../entry_method_exploration/20261208_e258_sensitivity_overhead_gate_v1/gate_freeze.json) 1a5dbb1cf599e25f433f3cd5d691348a30603e8ec8d742a75cca1ababd6371d2
- E259 [analysis/hnsw_plugin_overhead.csv](../entry_method_exploration/20261208_e259_hnsw_plugin_generality_v1/analysis/hnsw_plugin_overhead.csv) 74cbea46db4497dd82a52e7779bddb8f19d4867355704f5c7d967b90ad86d50a
- E259 [analysis/hnsw_plugin_points.csv](../entry_method_exploration/20261208_e259_hnsw_plugin_generality_v1/analysis/hnsw_plugin_points.csv) 71b187828cf54bcde40192fbc96a2a9b60b0955a083f5cb1afa4e4b90af3ab20
- E259 [analysis/hnsw_plugin_targets.csv](../entry_method_exploration/20261208_e259_hnsw_plugin_generality_v1/analysis/hnsw_plugin_targets.csv) 0d483cc7b9a72498ea6cbd5dd57933e08626ed94ac580b308c973f451b771c1c
- E260 [analysis/compiler_mechanism.csv](../entry_method_exploration/20261208_e260_paper_assets_v1/analysis/compiler_mechanism.csv) 12ddb6ff3847234e5c383c91fa2056b20e29fcd180c58d876f5b094a097521e1
- E260 [analysis/dataset_specs.csv](../entry_method_exploration/20261208_e260_paper_assets_v1/analysis/dataset_specs.csv) c7e4bd637c07cb74781045c6e77933dc3e1eca6468466f9f91a4e2a69ef00b1e
- E260 [analysis/greedy64_multimodal_all4.csv](../entry_method_exploration/20261208_e260_paper_assets_v1/analysis/greedy64_multimodal_all4.csv) 8843f4988729bcc2dbff808706c3976eb94e3742f559cdce45fa34e9d6ab7c21
- E260 [analysis/greedy64_new_points.csv](../entry_method_exploration/20261208_e260_paper_assets_v1/analysis/greedy64_new_points.csv) 7371942b105ad0718ef4a7bc43c3db33c9cbbb780bb2a9f99e0a6648483d7bab
- E260 [analysis/greedy64_update_costs.csv](../entry_method_exploration/20261208_e260_paper_assets_v1/analysis/greedy64_update_costs.csv) 68fea735fe67a7ce7b3fd8a9f7e57205bbccc9dc10e4bffcac13daa221c7091a
- E261 [analysis/laion2m_compiler_mechanism.csv](../entry_method_exploration/20261208_e261_laion2m_authoritative_v1/analysis/laion2m_compiler_mechanism.csv) d1b169b6293f7060fded1cc0a30cea5ddbd9d3c2340cf33cdaa3e0c41adcd17b
- E261 [analysis/laion2m_compiler_per_query.csv](../entry_method_exploration/20261208_e261_laion2m_authoritative_v1/analysis/laion2m_compiler_per_query.csv) b995dc6df09891c7d512862d9fdd7efe11e2fe16cda36df03bb7fbdb046dc3fe
- E261 [analysis/laion2m_main_points.csv](../entry_method_exploration/20261208_e261_laion2m_authoritative_v1/analysis/laion2m_main_points.csv) 459cae3a3e3af0187d06b302d4311ae7d055bac091951b22fd6ee8c756f83e93
- E261 [analysis/laion2m_main_targets.csv](../entry_method_exploration/20261208_e261_laion2m_authoritative_v1/analysis/laion2m_main_targets.csv) 90b7f3d5d8e432bf2abec8f1adabc0857d98fb461555fa2b8a75c16144cecada
- E261 [analysis/laion2m_overhead_and_gate.csv](../entry_method_exploration/20261208_e261_laion2m_authoritative_v1/analysis/laion2m_overhead_and_gate.csv) ac245e84ebc5e9ee55b1f9943057b5cac190c9039c6952ea49408224f7c658ce
- E261 [configs/paper_sources/data_manifest.json](../entry_method_exploration/20261208_e261_laion2m_authoritative_v1/configs/paper_sources/data_manifest.json) 1c950c9e36c52c2588efc7eab6272fa14f6a2fba21c4451bfea3358f6b6726af
- E261 [formal_freeze.json](../entry_method_exploration/20261208_e261_laion2m_authoritative_v1/formal_freeze.json) 1f3acbef1fcaaca41cc6e890236c938a77899330087b9dd00b87774a4bc54364
- E261 `models/gt10/hard.W.f32` 14c239442953eee7d6a38ec2087e2e441ab96743fb051eb361f76dd60e39c5c5 ([recorded size](../entry_method_exploration/20261208_e261_laion2m_authoritative_v1/configs/paper_sources/router_payload_sizes.json))
- E261 `models/gt10/hard.micro.hnsw` 96b94c67201517ead48da5d169eb9433ceafeeb5a71a6ce66cb8ab37d0a4f31b ([recorded size](../entry_method_exploration/20261208_e261_laion2m_authoritative_v1/configs/paper_sources/router_payload_sizes.json))
- E261 `models/gt10/ids.i32` 951fca38adee8490e008b38594d79ec1e03c83bc80a9b077073973bfd37e7ceb ([recorded size](../entry_method_exploration/20261208_e261_laion2m_authoritative_v1/configs/paper_sources/router_payload_sizes.json))

</details>
