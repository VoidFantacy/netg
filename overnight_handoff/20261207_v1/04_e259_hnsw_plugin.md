请执行论文第四批（收官加分）跨索引泛化实验（命名为 `E259_hnsw_plugin_generality_v1`），在 `COCO` 和 `WebVid 2.5M` 两套多模态 raw-IP 数据集上，验证我们的两阶段非侵入式框架（**GT10 画像入口路由 + 分区拟阵次模残差补全**）不局限于 NSG，同样可以零改边、直接插件式加速 **冻结 HNSW**。全程自主完成，输出简洁、以表格与 CSV 为主，禁止冗长免责叠甲。

## 1. 冻结 HNSW 索引与非侵入式插件实现
- 直接复用 E255 已构建并封存的 `IndexHNSWFlat` raw-IP 索引（`/data/netg/ACSG/entry_method_exploration/20261207_e255_paper_main_baselines_v1/indices/coco.faiss` 与 `webvid2_5m_light_v1.faiss`，M=32, efConstruction=200），**严禁修改或重建 HNSW 图的任何一条边**。
- **实现 4 条严格对齐的评测臂**：
  1. `HNSW`：原生 Faiss `IndexHNSWFlat` 搜索（从顶层单入口逐层下降至 layer-0 后按 `efSearch` 贪心搜索），并核对同 `efSearch` 点与 E255 原生返回一致。
  2. `HNSW+GT10`（仅模块一：入口路由）：复用 E255 冻结的完全相同的 GT10 画像与 Micro-HNSW 路由器（6.13 MB），跳过 HNSW 上层单入口下降，直接将路由器输出的 3 个真实 base ID（去重、验界）作为初始种子注入冻结 HNSW 的 **layer-0** 搜索队列与 `VisitedTable`，复用完全相同的 Faiss HNSW layer-0 邻接表、距离计算器与 `efSearch` 终止条件返回 Top-K。
  3. `HNSW+GT10+Greedy32`（模块一 + 模块二，$B=32$）：在与 E257 完全相同的合法训练查询（COCO 20,096 条、WebVid 24,192 条，零测试集泄漏）上，运行 `HNSW+GT10` 在三档 `efSearch`（如 `176, 192, 208`）下的真实 K100 主搜索并收集实际漏点；使用与 E257 完全相同的单阶段从零分区拟阵次模贪心编译器生成 $B=32$ 补点表。在线复用同一 3 个 GT10 入口 ID 查表、去重并排除主返回、使用原 raw-IP 精确评分并与主返回严格 Top-K 合并。
  4. `HNSW+GT10+Greedy64`（模块一 + 模块二，$B=64$）：同上，表容量 $B=64$。

## 2. 严格评测与口径对齐
- **测试查询与指标**：使用与 E255/E257 完全一致的 3,072 条公开测试查询物理行，真实 `K=1` 和 `K=100` 分开搜索，raw-IP 度量。
- **参数网格**：扫描覆盖 E255 代表召回门槛的 `efSearch` 网格（例如 K=1 约 12–15 档，如 `32, 48, 64, 80, 100, 128, 160, 192, 224, 256, 320, 400, 512`；K=100 要求 `efSearch >= 100`，如 `100, 112, 128, 144, 160, 176, 192, 208, 224, 256, 288, 320, 400, 512`，可视需要微调以完整覆盖 E255 代表门槛）。
- **计时协议**：严格 `taskset -c 15` 单线程（`threads=1`，`OMP/OPENBLAS/BLAS/MKL/NUMEXPR=1`），四条臂按 `efSearch` 轮转、每点两遍完整墙钟取算术平均 QPS，两遍返回逐字一致；全部计时结束后统一用冻结公开 GT 计分，并对 L200/ef200 补点合并做独立标量全排序核验。
- **开销记录**：记录 `HNSW+GT10` 教师漏点收集耗时、Greedy32/64 表编译耗时与表字节数（与冻结 HNSW 内存作对比）。

## 3. 硬性存储与纪律约束
- 所有新产物存放在 `/data/netg/ACSG/entry_method_exploration/20261208_e259_hnsw_plugin_generality_v1/` 下（严禁写 `/root`）。
- 严禁修改 E255–E258 及历史 seal/manifest/生产代码。

## 4. 交付物（放在 `/data/netg/ACSG/entry_method_exploration/20261208_e259_hnsw_plugin_generality_v1/`）
- `analysis/hnsw_plugin_points.csv`（列：`dataset,metric,method,K,efSearch,recall,qps_mean,qps_r1,qps_r2`）
- `analysis/hnsw_plugin_targets.csv`（对齐 E255 代表召回门槛，同表对比 `HNSW`、`HNSW+GT10`、`HNSW+GT10+Greedy32`、`HNSW+GT10+Greedy64` 的最快达标 `efSearch`、实际 Recall、QPS 及相对原生 `HNSW` 的加速比）
- `analysis/hnsw_plugin_overhead.csv`（离线编译耗时、插件额外内存 MB 及占比）
- `analysis/fig_hnsw_plugin.pdf` & `.png`（英文论文级 2×2 矢量图：WebVid 2.5M 与 COCO × Recall@1 与 Recall@100，清晰对比上述 4 条 HNSW 线）
- `report.md`（简洁清晰，不超过 90 行，直接给出核心表格与明确结论）
- 同步更新 `/data/netg/ACSG/summary.md` 和 `/data/netg/ACSG/s-experiment.md` 顶部索引条目。
