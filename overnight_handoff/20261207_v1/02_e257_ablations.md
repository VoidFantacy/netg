请执行论文核心机制消融实验（命名为 `E257_core_ablations_v1`），在 `WebVid 2.5M` 和 `COCO` 两套代表性多模态 raw-IP 数据集上，完成审稿人必看的两项核心消融。全程自主完成，输出简洁、以表格和 CSV 为主，禁止冗长免责叠甲。

## 消融 A：残差造表目标消融（验证分区拟阵次模贪心 vs 简单按频次统计，以及单阶段从零贪心 vs 两阶段续填）
- **严格控制变量**：
  - 使用与 E251/E254/E255 完全一致的底库、冻结 NSG 图、GT10 画像路由、SPAN4 主搜索内核、3,072 条公开测试查询与 L 网格（真 `K=1` 与 `K=100`）。
  - 所有表均严格基于完全相同的合法训练查询与三档（L176/192/208）K100 真实漏点集合（WebVid 24,192 条、COCO 20,096 条，零测试集泄漏），且每行容量均为 `B=64`（在线同样走三入口查表、去重排除主返回、原 raw-IP 精算与严格合并）。
- **同台对比 5 条臂**：
  1. `GT10`（无补点，纯路由基线）
  2. `Freq64`（**每 hub 独立按频次取 Top-64**：对每个 hub `h`，仅按路由到 `h` 的训练查询遗漏事件出现次数降序取前 64 个 base ID，平票按 ID 升序；不考虑跨三入口的去重边际收益）
  3. `Greedy64`（**单阶段从零次模贪心**：从空表出发直接最大化分区拟阵次模覆盖目标 $F(T) = \sum_{i,L}\sum_{x\in M_{i,L}} \mathbb{1}[x \in \bigcup_{h\in H(q_i)} T_h]$、约束 $|T_h| \le 64$，直接对应 $1/2$-近似比定理）
  4. `SingleL176-64`（同样本、仅用单档 L176 教师漏点做单阶段从零次模贪心至 64，对比单档 vs 多档监督）
  5. `Mixed64`（E255 封存的两阶段 B32 前缀续填版本，核对原生返回与 E255 逐字一致）
- **额外必测机制指标（支撑理论解释）**：
  - 统计 `Freq64`、`Greedy64`、`SingleL176-64`、`Mixed64` 各自的：(a) 训练漏点联合覆盖率 $F(T)$（绝对事件数与占比）、(b) 3 入口并集去重后的平均每查询有效唯一候选数（证明次模贪心显著减少三路重复候选！）、(c) 测试集 L200 漏点覆盖率与净救回成员数、(d) 表编译时间（秒）。

## 消融 B：跨路由模块解耦（补全 2×2 消融：`GATE` vs `GATE + Residual`）
- **目的**：证明我们的次模残差补全模块不绑定于 GT10 路由，直接挂到现有入口基线 **GATE** 上同样能获得显著端到端 Recall–QPS 加速。
- **实现与严格对齐**：
  - 复用 E255 冻结的 `GATE` 路由模型（输出 3 个真实 base ID）与冻结 NSG SPAN4 主图搜索。
  - 在与消融 A 完全相同的合法训练查询上，跑 GATE 在 L176/192/208 下的真实 K100 主搜索，收集其实际遗漏事件，使用完全相同的单阶段次模贪心编译器分别编译 `B=32`（`GATE+Greedy32`）和 `B=64`（`GATE+Greedy64`）补点表（记录离线耗时与表字节数）。
  - 在与 E255 完全相同的 3,072 条公开测试查询与 L 网格上，同台单线程评测 `GATE`、`GATE+Greedy32`、`GATE+Greedy64`（并汇总 `NSG`、`GT10`、`GT10+Greedy64`、`GT10+Mixed64` 形成完整 2×2 交互对照表）。

## 硬性纪律与存储约束
- 所有新产物存放在 `/data/netg/ACSG/entry_method_exploration/20261208_e257_core_ablations_v1/` 下（严禁写 `/root`）。
- 全部正式计时严格 `taskset -c 15` 单线程（`threads=1`，`OMP/OPENBLAS/BLAS/MKL/NUMEXPR=1`），每点两遍完整墙钟取算术平均 QPS，两遍返回逐字节一致，GT 只在全部计时完成后统一计分。
- 严禁修改 E255/E256 及历史 seal/manifest/生产代码。

## 交付物（放在 `/data/netg/ACSG/entry_method_exploration/20261208_e257_core_ablations_v1/`）
- `analysis/ablation_compiler_points.csv`、`analysis/ablation_compiler_targets.csv`、`analysis/ablation_compiler_mechanism.csv`（含训练覆盖 $F(T)$、每查询三路去重后唯一候选数、测试漏点覆盖与净救回、编译耗时）
- `analysis/ablation_gate_plugin_points.csv`、`analysis/ablation_gate_plugin_targets.csv`（含完整 2×2 交互对比：NSG / GATE / GATE+Greedy32 / GATE+Greedy64 / GT10 / GT10+Greedy64 / GT10+Mixed64）
- `analysis/fig_ablation_compiler.pdf` & `.png`、`analysis/fig_ablation_gate_plugin.pdf` & `.png`（英文论文级矢量图，展示 WebVid & COCO 的 K1 和 K100 对比）
- `report.md`（简洁清晰，不超过 100 行，直接给出核心表格与明确结论）
- 同步更新 `/data/netg/ACSG/summary.md` 和 `/data/netg/ACSG/s-experiment.md` 的顶部索引条目。
