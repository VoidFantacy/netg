请执行最终整合任务（命名为 `E260_paper_assets_v1`），完成两件高价值收尾工作：补齐 `Flickr30k` 和 `Yandex first10M` 的完整训练集单阶段 `Greedy64`（使论文主方法在全部 4 套多模态集上统一为严格满足 $1/2$-近似比的单阶段次模贪心），并从 `E255`–`E260` 已封存 CSV 机器自动生成一套可直接放入英文 LaTeX 论文的表格与高清矢量图。全程自主完成，禁止冗长免责叠甲。

## 任务 1：补齐 `Flickr30k` 和 `Yandex first10M` 的单阶段 `Greedy64`
- 复用 E251/E254/E255 冻结的底库、NSG 图、GT10 画像路由、SPAN4 主搜索内核、3,072 条公开测试查询与 L 网格（真 `K=1` 与 `K=100`），以及各自完整的合法训练查询（Flickr30k 20,096 条、Yandex 24,192 条，零测试集泄漏）。
- 使用与 E257 完全相同的单阶段从零分区拟阵次模贪心编译器（基于 L176/192/208 三档 K100 真实漏点），编译 `Greedy64`（及 `Freq64` 仅作离线覆盖/去重对比，不需给 Freq64 跑全网格计时）。
- 在 CPU15 单线程（`taskset -c 15`，`threads=1`，`OMP/OPENBLAS/BLAS/MKL/NUMEXPR=1`）下，按与 E255 相同的 L 网格对 `Flickr30k` 和 `Yandex first10M` 跑 `GT10`、`GT10+Mixed64`（核对与 E255 逐字一致）、`GT10+Greedy64` 两遍正式墙钟计时，输出：
  - `/data/netg/ACSG/entry_method_exploration/20261208_e260_paper_assets_v1/analysis/greedy64_multimodal_all4.csv`（汇总 COCO/WebVid 来自 E257 与 Flickr30k/Yandex 来自 E260 的全部 4 套多模态 `Greedy64` 对比数据）。

## 任务 2：生成论文可直接使用的英文素材包（`/data/netg/ACSG/paper_assets_20261208/`）
所有数值必须直接由脚本读取 `E255`、`E256`、`E257`、`E258`、`E259`、`E260` 的已核验 CSV 生成，**严禁手工抄数或编造任何数值**。

### 统一学术方法命名（图与表完全一致）
- `NSG`、`GATE`、`HNSW`、`RoarGraph`
- `Ours-Route`（对应纯 GT10 入口路由）
- `Ours-B32`（对应 GT10+B32 / Greedy32）
- `Ours`（在主表/主图中采用单阶段 `GT10+Greedy64` 或在图注清楚对应；同时在消融表中分别清晰标出 `Freq64`、`Single-L176`、`Two-Stage (Mixed64)`、`Submodular (Greedy64)`）

### 6 套高清英文论文矢量图（放入 `/data/netg/ACSG/paper_assets_20261208/figures/`，同时输出 `.pdf` 与 `.png`，300 dpi，无拥挤小插图 `Full recall range`，字号适配双栏英文论文）：
1. `fig1_main_multimodal_k1.pdf/.png`：4 套多模态 Recall@1–QPS（NSG, GATE, HNSW, RoarGraph, Ours-Route, Ours），横轴精准聚焦共同高兴趣召回区间，视觉清晰突出右上角优势。
2. `fig2_main_multimodal_k100.pdf/.png`：4 套多模态 Recall@100–QPS（同上 6 条线）。
3. `fig3_ablation_2x2_gate.pdf/.png`：2×2 消融阶梯图（WebVid & COCO × K1 & K100：NSG, GATE, GATE+SRC-32, GATE+SRC-64, Ours-Route, Ours）。
4. `fig4_sensitivity_B_Ntrain.pdf/.png`：容量 $B$ 与训练规模 $N_{\text{train}}$ 敏感性图（WebVid & COCO）。
5. `fig5_latency_and_gate.pdf/.png`：左图为 7 集 L200 在线阶段延迟堆叠条形图，右图为 7 集离线自适应开关 $\Delta R_{\text{cal}}$ 柱状图（绿 ENABLE / 橙 DISABLE）。
6. `fig6_hnsw_plugin.pdf/.png`：冻结 HNSW 插件泛化 2×2 图（WebVid & COCO × K1 & K100：HNSW, HNSW+Route, HNSW+Route+SRC-32, HNSW+Route+SRC-64）。

### 6 张可直接 `\input{}` 的英文 LaTeX `booktabs` 表格（放入 `/data/netg/ACSG/paper_assets_20261208/tables/`）：
1. `tab1_datasets.tex`：7 数据集规格表（规模 $N$、维度 $d$、度量、训练/测试划分、Hub 数 $H$）。
2. `tab2_main_multimodal.tex`：4 多模态代表召回门槛主对比表（NSG / GATE / HNSW / RoarGraph / Ours-Route / Ours-B32 / Ours，加粗冻结图最快、下划线全场最快）。
3. `tab3_roargraph_tradeoff.tex`：二维权衡表（RoarGraph 整图重构耗时/峰值内存/图体积 vs 我方冻结图插件更新耗时/插件内存/占比 + QPS 对比）。
4. `tab4_ablations.tex`：编表消融（Freq64 vs Single-L176 vs Mixed64 vs Greedy64 的训练覆盖 $F(T)$、每查询三路重复数、L200 救回数与达标 QPS）+ 跨路由 `GATE+SRC` 加速比。
5. `tab5_overhead_and_gate.tex`：7 集系统开销（内存、在线微秒分段）+ 零泄漏离线开关（校准覆盖率、$\Delta R_{\text{cal}}$、自动决策与 110 门槛总胜率）。
6. `tab6_hnsw_plugin.tex`：冻结 HNSW 插件泛化表（WebVid & COCO，展示 38/38 全胜与最高 2.38× 加速）。

## 硬性约束与交付
- 所有实验产物放在 `/data/netg/ACSG/entry_method_exploration/20261208_e260_paper_assets_v1/`，论文素材包放在 `/data/netg/ACSG/paper_assets_20261208/`，严禁写 `/root`、严禁改动 E255–E259 封存文件。
- 完成后编写简洁的 `/data/netg/ACSG/paper_assets_20261208/MANIFEST.md` 和 `entry_method_exploration/20261208_e260_paper_assets_v1/report.md`（均不超过 90 行），并同步更新 `summary.md` 和 `s-experiment.md` 顶部条目。
