# ACSG 终版论文素材 v2

本页提供八幅图的 PDF 和 PNG 及六张 LaTeX 表。比较口径、完整训练 refit、固定召回门槛和源文件 SHA-256 见 [MANIFEST.md](MANIFEST.md)。论文排版用矢量 PDF，表格加载 `booktabs`。

## 图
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

## 表

- [Dataset specifications](tables/tab1_datasets.tex)
- [Main multimodal comparisons](tables/tab2_main_multimodal.tex)
- [RoarGraph update and throughput tradeoffs](tables/tab3_roargraph_tradeoff.tex)
- [Compilation, cross-router, and module ablations](tables/tab4_ablations.tex)
- [Overhead and switch outcomes](tables/tab5_overhead_and_gate.tex)
- [Frozen HNSW transfer](tables/tab6_hnsw_plugin.tex)

## 实验依据

- [E255 七集六方法论文基线](../entry_method_exploration/20261207_e255_paper_main_baselines_v1/report.md)
- [E256 RoarGraph 跨模态基线](../entry_method_exploration/20261207_e256_roargraph_baseline_v1/report.md)
- [E257 编表与跨路由消融](../entry_method_exploration/20261208_e257_core_ablations_v1/report.md)
- [E258 敏感性、分段开销与开关](../entry_method_exploration/20261208_e258_sensitivity_overhead_gate_v1/report.md)
- [E259 冻结 HNSW 插件验证](../entry_method_exploration/20261208_e259_hnsw_plugin_generality_v1/report.md)
- [E260 四集完整训练 Greedy64](../entry_method_exploration/20261208_e260_paper_assets_v1/report.md)
- [E261 LAION-2M 独立跨模态评测](../entry_method_exploration/20261208_e261_laion2m_authoritative_v1/report.md)

## 复绘

在仓库根目录安装 NumPy 和 Matplotlib 后运行下列命令。复绘检查 33 个封存分析 CSV、RoarGraph 训练接入元数据和 LAION 数据身份。LAION 路由存储量使用与封存 SHA-256 对应的已核文件尺寸。完整检索复测另需各实验协议中的数据、索引、模型、上游代码和运行环境。E256 的 `src/compile_search.sh` 从报告指定的 RoarGraph 版本生成兼容源码，随实验发布 [兼容补丁](../entry_method_exploration/20261207_e256_roargraph_baseline_v1/src/search_compat.patch)。

```bash
python -B paper_assets_20261208_v2/build_assets_v2.py
```
