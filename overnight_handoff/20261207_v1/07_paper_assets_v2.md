请基于已封存的 `E255`–`E261` 全部实测 CSV，重新生成一套**单主方法口径（唯一 `Ours` = 离线自动开关版，零 cherry-picking）且完整纳入 `LAION-2M`（共 8 套数据集）**的英文论文终版图与 LaTeX 表格，输出到新目录 `/data/netg/ACSG/paper_assets_20261208_v2/`（保留原 `paper_assets_20261208/` 不改动，不重跑任何检索实验）。

## 核心口径要求（必须严格遵守）
1. **主对比图与主表中，我方只出现唯一 1 个方法：`Ours`（自动开关统一系统）**：
   - `Ours` 在所有数据集上默认开启入口路由（GT10），并由零测试集泄漏的 80%/20% 离线校准开关（$\Delta R_{\mathrm{cal}} > 0$，已于 E258 & E261 验证 8/8 全部正确）自动决定是否开启 $B=64$ 单阶段次模残差补全（`Greedy64`）：
     - 自动 **ENABLE**（运行 `Routing + Greedy64`）：`COCO`、`Flickr30k`、`WebVid 2.5M`
     - 自动 **DISABLE**（运行 `Routing`）：`LAION-2M`、`Yandex first10M`、`Deep10M`、`BIGANN-SIFT10M`、`GIST1M`
   - **主图与主表中严禁再出现 `Ours-B32` 或 `Ours-Route`！** 主对比曲线只有清晰干净的 5 条线：`NSG`、`GATE`、`HNSW`、`RoarGraph`、**`Ours`**（红色加粗实线，图题括号中简明标注开关状态，如 `WebVid 2.5M (SRC: ON)`、`LAION-2M (SRC: OFF)`）。
   - `Ours w/o SRC`（即纯路由 GT10）**仅在消融图/消融表**出现；$B=32$ **仅在超参敏感性图**出现。
2. **所有数值必须直接从 `E255`–`E261` 封存 CSV 脚本读取并校验 SHA-256，严禁手抄或编造**。

## 需要生成的论文图（`/data/netg/ACSG/paper_assets_20261208_v2/figures/`，同时输出矢量 `.pdf` 与 300 dpi `.png`，英文双栏排版、无拥挤小插图、配色统一清晰）：
1. `fig1_main_4datasets_k1.pdf/.png` & `fig2_main_4datasets_k100.pdf/.png`（**旗舰 2×2 四主力跨模态集**：`WebVid 2.5M (SRC: ON)`、`LAION-2M (SRC: OFF)`、`Yandex first10M (SRC: OFF)`、`COCO (SRC: ON)`，仅 5 条线：`NSG`, `GATE`, `HNSW`, `RoarGraph`, `Ours`；横轴精准聚焦高兴趣召回区间，视觉清晰干净）。
2. `fig1b_main_5datasets_k1.pdf/.png` & `fig2b_main_5datasets_k100.pdf/.png`（**全量 5 跨模态集备选版**：上述 4 集 + `Flickr30k (SRC: ON)`，同样仅 5 条线）。
3. `fig3_ablation_2x2_gate.pdf/.png`（**2×2 模块消融与跨路由泛化**：WebVid 2.5M & COCO × K=1 & K=100，对比 `NSG`, `GATE`, `GATE+SRC`, `Ours w/o SRC`, `Ours`；注意简洁只画 $B=64$ 不再堆砌 B32 曲线）。
4. `fig4_sensitivity_B_Ntrain.pdf/.png`（超参敏感性：$B \in \{0, 8, 16, 32, 48, 64, 96, 128\}$ 与 $N_{\text{train}}$，WebVid & COCO）。
5. `fig5_latency_and_gate_8datasets.pdf/.png`（**8 数据集全景图**：左图 8 集 L200 微秒级在线阶段拆解，右图 8 集零泄漏离线开关 $\Delta R_{\mathrm{cal}}$ 柱状图，清晰展示 3 绿 ENABLE + 5 橙 DISABLE）。
6. `fig6_hnsw_plugin_3datasets.pdf/.png`（**冻结 HNSW 跨索引泛化 3×2 图**：`WebVid 2.5M`、`LAION-2M`、`COCO` × K=1 & K=100，简洁 3 条线：`HNSW`, `HNSW+Route`, `HNSW+Route+SRC`）。

## 需要生成的英文 LaTeX `booktabs` 表格（`/data/netg/ACSG/paper_assets_20261208_v2/tables/`）：
1. `tab1_datasets.tex`（8 数据集完整规格表，含 `LAION-2M`）
2. `tab2_main_multimodal.tex`（5 跨模态集主对比表：**只列 5 列方法 `NSG | GATE | HNSW | RoarGraph | Ours` + 一列 `SRC` 开关状态（ON/OFF）**，加粗冻结图最快、下划线全场最快）
3. `tab3_roargraph_tradeoff.tex`（5 跨模态集二维权衡表：RoarGraph 整图重构 vs 我方冻结图插件更新耗时/内存/QPS 比）
4. `tab4_ablations.tex`（编译消融 `Freq64` vs `Single-L176` vs `Two-Stage` vs `Submodular (Greedy64)` 含 LAION-2M 去重数据 + `GATE+SRC` 跨路由消融 + `Ours w/o SRC` vs `Ours` 模块拆解）
5. `tab5_overhead_and_gate.tex`（8 数据集系统开销与微秒分段 + 8 集离线开关决策及全门槛胜率）
6. `tab6_hnsw_plugin.tex`（WebVid / LAION-2M / COCO 三集冻结 HNSW 泛化表）

完成后输出简洁的 `/data/netg/ACSG/paper_assets_20261208_v2/MANIFEST.md` 和一键复现脚本 `build_assets_v2.py`。全程不要写冗长免责声明。
