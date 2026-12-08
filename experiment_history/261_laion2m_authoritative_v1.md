# E261 官方 LAION-400M 的 LAION-2M 跨模态基准

从官方图像分片 0/1 按物理行取首批 2,000,000 条有限非零底库向量。从独立文本分片 2 确定性打乱、排除无效/重复向量及与 WebVid 公共查询相同的向量，得到 24,192 条训练与 3,072 条测试。与 WebVid、COCO、Flickr30k 公共查询的精确字节交集为零。基于 raw IP 生成 train/test GT100。记录来源、物理身份、源/衍生 SHA-256 和范数分布，转换校验后移除源大分片。

NSG 沿 WebVid 参数重建并冻结，查询复用 E211 SPAN4。GATE 沿 E255/E97 生成真实 hub、拓扑特征及隔离标签。以 19,353 条 fit 拟合 H815 的 QGT、hard/soft GT10 和 Micro-HNSW，由 4,839 条 calibration 的实际 K100/L200 选择 hard。RoarGraph 用全部合法训练 query/GT 建整图。全训练 GT10、GATE 和 HNSW+GT10 的真 K100 三深度遗漏由 E257 编译。自动开关使用独立 fit-only L200 表，冻结为 DISABLE。

E261 主矩阵真 K1/K100 共 664 点、1328 批。每点两遍 CPU15 单线程完整计时，正式结束后评分，返回逐字节一致。E258 独立分段 12 点，开关对照 5 点。HNSW 文件的全量 SHA-256 前后一致。完整 Greedy64 对纯 GT10 在 13/36 个共同固定召回门槛均值更快，慢遍仍快 13 个。GATE 补点为 8/36（慢遍仍快 8），HNSW 补点对 HNSW+GT10 为 14/37（慢遍仍快 14）。

[报告](../entry_method_exploration/20261208_e261_laion2m_authoritative_v1/report.md) · [原协议](../entry_method_exploration/20261208_e261_laion2m_authoritative_v1/protocol.md) · [数据身份](../entry_method_exploration/20261208_e261_laion2m_authoritative_v1/configs/paper_sources/data_manifest.json) · [固定门槛](../entry_method_exploration/20261208_e261_laion2m_authoritative_v1/analysis/laion2m_main_targets.csv) · [计时收据](../entry_method_exploration/20261208_e261_laion2m_authoritative_v1/timing_complete.json) · [封存](../entry_method_exploration/20261208_e261_laion2m_authoritative_v1/seal.json)
