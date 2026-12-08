# E259 冻结 HNSW 泛化

COCO 与 WebVid 2.5M 沿用 E255 的 raw-IP IndexHNSWFlat（M32、efConstruction200）、GT10 画像、Micro-HNSW 与每集 3,072 个公开物理评测行。原生臂保留顶层下降。其余三臂调用 Faiss 原 layer-0 多入口函数，三个去重验界后的真实 base ID 共用一个候选队列和原 VisitedTable。图文件全量 SHA-256 前后一致。

训练沿用 E257 的 20,096 和 24,192 条合法训练行与冻结 GT100。真实 routed HNSW K100 用 ef176/192/208 收集漏点。复用 E257 原二进制依分区容量分别从空表编译 B32 和 B64。线上三路查表、去重、排除主返回、原 raw-IP 精算和严格合并计入完整墙钟。训练与评测物理窗向量身份互斥，COCO 另核源组互斥。

真 K1/K100、CPU15 单线程、296 点、592 批。两遍完整返回逐字一致，66 个原生交叠点与 E255 四字段逐字一致，ef200 独立标量全排序核验 24,576 次。正式计时结束后统一使用冻结公开 GT 评分。

Greedy32 和 Greedy64 各自在 38/38 个固定门槛慢遍快于原生 HNSW 及纯 HNSW+GT10 的快遍（WebVid 25、COCO 13）。完整插件的最高均值比为 2.375×，在 WebVid 2.5M Recall@1 ≥ 90.00%。实际达标 ef、收益边界和额外内存见报告与原表。

评分脚本补齐缺失导入后，从保存的正式返回重算。[首次日志](logs/driver.log) · [评分日志](logs/analysis.log)

[报告](report.md) · [协议](protocol.md) · [输入锁](inputs.json) · [执行冻结](execution_freeze.json) · [计时收据](timing_complete.json) · [评分及核验](analysis/audit.json)
