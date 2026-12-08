请执行论文第三批收官实验（命名为 `E258_sensitivity_overhead_gate_v1`），完成审稿人必看的超参敏感性、在线阶段耗时拆解与 7 集离线自适应启用判据。全程自主完成，输出简洁、以表格与 CSV 为主，不要写冗长免责叠甲。

## 任务 A：超参敏感性分析（`WebVid 2.5M` 与 `COCO`，真 K=1 和 K=100）
复用 E257 冻结的底库、NSG 图、GT10 画像路由、SPAN4 主核、3,072 条测试查询及合法训练三档漏点日志（L176/192/208，零测试集泄漏），使用干净的单阶段次模贪心编译器 `GreedyB`：
1. **表容量 $B$ 敏感性**：$B \in \{0, 8, 16, 32, 48, 64, 96, 128\}$（$B=0$ 即纯 GT10）。
   - 为兼顾速度与精度，在每集选取覆盖关键工作区与代表门槛的紧凑 L 网格（至少包含 10–12 个代表 L，确保覆盖 WebVid K1@84%、K100@75.5% 和 COCO K1@98.5%/99%、K100@97%，且包含固定 `L=200`）。
   - 记录每个 $B$ 的表字节数、编译时间、L200 测试净救回与实际精算数、以及 CPU15 单线程两遍完整墙钟 QPS（包含同 L 曲线及代表门槛的达标 QPS vs $B$）。
2. **训练查询规模 $N_{\text{train}}$ 敏感性**（固定 $B=64$，单阶段次模贪心 `Greedy64`）：
   - 仅重编残差表（保持冻结 GT10 路由不变），按确定性顺序取合法训练查询前缀 $N_{\text{train}} \in \{2000, 4000, 8000, 16000, \text{Full}\}$（Full 为 WebVid 24,192 / COCO 20,096）。
   - 在上述紧凑 L 网格下测每个 $N_{\text{train}}$ 的编译时间、L200 测试净救回、以及代表召回门槛下的 CPU15 单线程达标 QPS。

## 任务 B：7 数据集在线延迟拆解与完整系统开销总表
1. 在全部 7 套数据集（`COCO`, `Flickr30k`, `WebVid 2.5M`, `Yandex first10M`, `Deep10M`, `BIGANN-SIFT10M`, `GIST1M`）的 `L=200`（真 K=1 与 K=100）上，使用独立分段计时进程（CPU15 单线程，不污染正式无插桩 QPS），精确拆解 `GT10+Mixed64`（以及 WebVid/COCO 的 `GT10+Greedy64`）单次查询各阶段微秒耗时与占比：
   - `t_route_us`（Micro-HNSW 入口路由）
   - `t_main_search_us`（冻结 NSG 主图搜索）
   - `t_res_lookup_dedup_us`（3 路查表 + 去重 + 排除主返回）
   - `t_res_score_merge_us`（原 metric 精确精算 + Top-K 合并）
   - `t_total_us` 与对应无插桩正式 QPS 换算总微秒对照（检查插桩开销）。
2. 汇总生成论文可直接引用的 7 集系统开销总表 `analysis/overhead_7datasets.csv`（整合 E255/E257 收据：底库+NSG 内存 MB、插件总内存 MB 及占底图百分比、补点表 KB、离线构建耗时秒、L200 在线各阶段微秒及占比）。

## 任务 C：7 数据集离线自适应启用判据（完全零测试集泄漏）
为把“多模态显著提速（WebVid/COCO/Flickr30k）vs Yandex/经典 L2 收益微弱或负向”升格为可部署的自适应机制：
1. 在全部 7 套数据集上，将各自合法训练查询按确定性划分为 **80% fit / 20% calibration**（严禁触碰任何公开测试查询与测试 GT！）。
2. 用 80% fit 的 L200 K100 真实漏点编译 `Greedy64`（及 `Greedy32`）表，在 **20% calibration** 集上（仅离线评估，L200 K100）计算物理意义清晰、无需测试 GT 的判据指标：
   - `cal_miss_coverage`：校准集 K100 漏点被三路补点表覆盖的比例；
   - `cal_rescues_per_query`：校准集平均每查询可救回的漏点数；
   - `cal_rescue_per_100_evals`：每 100 次额外精算的期望救回成员数；
   - `cal_matched_cost_gain`（核心判据）：在校准集上，直接比较 `GT10+Greedy64` 在 `L=200` 的校准召回与纯 `GT10` 在“同端到端延迟预算”对应更大 `L`（如 `L=216/224`）下的校准召回差值 $\Delta R_{\text{cal}}$（若 $\Delta R_{\text{cal}} > 0$ 则判为 **ENABLE**，否则 **DISABLE**）。
3. 检验该零测试集泄漏的离线判据在 7 套数据集上的决策结果（是否自动开启 `{COCO, Flickr30k, WebVid 2.5M}`、关闭 `{Yandex first10M, Deep10M, BIGANN-SIFT10M, GIST1M}`），并汇总 **Auto-Gated 系统**在 7 集全部 110 个 E255 固定召回门槛上的综合表现！

## 硬性纪律与存储约束
- 所有产物存放在 `/data/netg/ACSG/entry_method_exploration/20261208_e258_sensitivity_overhead_gate_v1/` 下（严禁写 `/root`）。
- 所有正式测速严格 `taskset -c 15` 单线程（`threads=1`，`OMP/OPENBLAS/BLAS/MKL/NUMEXPR=1`），两遍取均值；严禁修改 E255–E257 及历史 seal/manifest/生产代码。

## 交付物（放在 `/data/netg/ACSG/entry_method_exploration/20261208_e258_sensitivity_overhead_gate_v1/`）
- `analysis/sensitivity_B_points.csv`、`analysis/sensitivity_B_targets.csv`
- `analysis/sensitivity_Ntrain_points.csv`、`analysis/sensitivity_Ntrain_targets.csv`
- `analysis/stage_latency_breakdown.csv`、`analysis/overhead_7datasets.csv`
- `analysis/offline_gate_7datasets.csv`
- `analysis/fig_sensitivity_B_Ntrain.pdf` & `.png`、`analysis/fig_latency_breakdown_and_gate.pdf` & `.png`（英文论文级矢量图）
- `report.md`（简洁清晰，不超过 110 行，直接呈现 4 张核心表与明确结论）
- 同步更新 `/data/netg/ACSG/summary.md` 和 `/data/netg/ACSG/s-experiment.md` 顶部索引条目。
