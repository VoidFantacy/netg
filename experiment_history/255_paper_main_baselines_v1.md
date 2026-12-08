# E255 七集六方法论文基线

E255 统一 COCO、Flickr30k、WebVid 2.5M、Yandex first10M 的 raw-IP 对照与 Deep10M、BIGANN-SIFT10M、GIST1M 的平方 L2 对照。五种 NSG 族方法包括固定入口 NSG、GATE、GT10、GT10+B32、GT10+Mixed64，独立索引基线采用 Faiss IndexHNSWFlat（M=32、efConstruction=200）。

四个多模态数据集的五种 NSG 族方法同期计时，GT10 三臂的 465 个原生返回与 E254 一致。经典 L2 复用 E253 已封存 GT10 三臂的 288 个点。E255 新测 1,296 点、2,592 批，汇总七集共 1,584 点和 110 个预定召回门槛。评测使用冻结物理查询行、真实 K=1/K=100、CPU15 单线程、两遍完整墙钟 QPS 算术均值。HNSW 离线构建使用 16 线程，耗时及内存独立记录。

四个多模态数据集的 66 个可达门槛由 HNSW、GT10、GT10+B32、GT10+Mixed64 分别领先 2、14、14、36 次。按已测 L/efSearch 选实际达标点，COCO K100、GIST1M K1/K100 和 WebVid K100 的 HNSW 网格覆盖缺口见报告。对照其他训练构建方式时沿用 E255 的门槛和输入身份。

- [实验报告](../entry_method_exploration/20261207_e255_paper_main_baselines_v1/report.md) · [协议](../entry_method_exploration/20261207_e255_paper_main_baselines_v1/protocol.md) · [执行冻结](../entry_method_exploration/20261207_e255_paper_main_baselines_v1/execution_freeze.json) · [封存](../entry_method_exploration/20261207_e255_paper_main_baselines_v1/seal.json)
- [逐点](../entry_method_exploration/20261207_e255_paper_main_baselines_v1/analysis/unified_points.csv) · [固定门槛](../entry_method_exploration/20261207_e255_paper_main_baselines_v1/analysis/unified_targets.csv) · [离线成本](../entry_method_exploration/20261207_e255_paper_main_baselines_v1/analysis/index_overhead.csv)
