# ACSG 研究快照 · 2026-12-08

生产入口仍采用 GT10。标准 Flat raw-IP 主搜使用 SPAN4，平方 L2 使用标量。
论文图表采用 E260 的单阶段 GT10+Greedy64。在固定召回下按各方法最快的实测配置比较，计时为 CPU15 单线程的两遍完整墙钟。

- [当前结论](../../summary.md) · [实现契约](../../spec.md) · [实验索引](../../s-experiment.md)
- [E254 四集同期原对照](../../entry_method_exploration/20261124_gt10_b32_mixed64_multimodal_v1/report.md) · [E255 七集主要基线](../../entry_method_exploration/20261207_e255_paper_main_baselines_v1/report.md) · [E256 RoarGraph](../../entry_method_exploration/20261207_e256_roargraph_baseline_v1/report.md)
- [E257 编表和 GATE 消融](../../entry_method_exploration/20261208_e257_core_ablations_v1/report.md) · [E258 敏感性、开销与开关](../../entry_method_exploration/20261208_e258_sensitivity_overhead_gate_v1/report.md) · [E259 HNSW 迁移](../../entry_method_exploration/20261208_e259_hnsw_plugin_generality_v1/report.md) · [E260 四集 Greedy64](../../entry_method_exploration/20261208_e260_paper_assets_v1/report.md)
- [6 套论文图和 6 张 LaTeX 表](../../paper_assets_20261208/MANIFEST.md) · [四集逐点 CSV](../../entry_method_exploration/20261208_e260_paper_assets_v1/analysis/greedy64_multimodal_all4.csv) · [素材验收](../../entry_method_exploration/20261208_e260_paper_assets_v1/delivery.json)

[11 月 24 日英文稿](../../papers/20261124_gt10_mixed64_v1/paper.tex)和[中文稿](../../papers/20261124_gt10_mixed64_v1/zh/paper.tex)保留原 Mixed64 内容。论文素材已切换到 Greedy64，正文同步仍待处理。

可以用随附的封存 CSV 和 matplotlib、NumPy 重生成论文图表。完整实验重跑另需冻结底库、图库、查询、GT、模型、教师返回和构建环境。实验目录内的输入锁和封存保留这些外部依赖的身份。Git 发布范围见[文件清单](manifest.json)。
