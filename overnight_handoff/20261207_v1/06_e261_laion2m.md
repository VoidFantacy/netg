请执行新增权威百万级跨模态数据集全套基准实验（命名为 `E261_laion2m_authoritative_v1`），引入官方 **LAION-400M** 的 200 万规模独立图文跨模态子集（**LAION-2M**，$N=2{,}000{,}000,\ d=512$，raw IP），严格对齐 `E255`–`E260` 的全部评测口径与安全内存约束。全程自主完成，输出简洁、以表格和 CSV 为主，禁止冗长免责叠甲。

## 1. 严格内存与磁盘安全红线（极重要！本机 123 GB RAM、无 Swap、`/` 仅剩 7.8 GB）
- **严禁向 `/` 或 `/root` 写入大文件**，所有下载、索引、中间缓存与 `TMPDIR` 必须放在 `/data/netg/ACSG/entry_method_exploration/20261208_e261_laion2m_authoritative_v1/` 下。
- **严防爆内存（OOM）**：
  - 全部离线索引构建（NSG / HNSW / RoarGraph / GATE）与精确 GT 计算必须**严格串行执行**，每个进程结束后释放内存再启动下一个；
  - 精确 GT100 计算按每批 ≤ 4,096 条查询分块执行，确保峰值内存全程安全控制在 **< 40 GB**；
  - 转换完 float32 底库与查询 `.fbin` 并校验 SHA-256 后，立即删除原始 3 GB `.npy` 分片及不再需要的临时大拷贝，保持 `/data` 空间充裕。

## 2. 权威数据源与零泄漏/零重合数据构造（`LAION-2M`）
- 从 LAION-400M 官方存储直接下载 3 个独立分片（已验证 HTTP 200 可直连）：
  - `https://deploy.laion.ai/8f83b608504d46bb81708ec86e912220/embeddings/img_emb/img_emb_0.npy`
  - `https://deploy.laion.ai/8f83b608504d46bb81708ec86e912220/embeddings/img_emb/img_emb_1.npy`
  - `https://deploy.laion.ai/8f83b608504d46bb81708ec86e912220/embeddings/text_emb/text_emb_2.npy`
- **底库（Base Images）**：取 `img_emb_0.npy` 和 `img_emb_1.npy` 中前 **2,000,000** 条有限非零向量转为 `float32`（$N=2{,}000{,}000,\ d=512$，约 4.10 GB），记录向量范数分布与 SHA-256。
- **查询（Independent Unpaired Text Queries）**：
  - 严格取自**完全不同的分片 `text_emb_2.npy`**（与 `img_emb_0..1` 无任何原始配对图文关系，彻底避免配对作弊，也彻底独立于 WebVid/COCO/Flickr30k！）。
  - 过滤非有限/零向量并做逐字节去重，核验与 WebVid 公开查询逐字节交集为 0。
  - 确定性划分为互不相交的：
    - `train_queries`：**24,192** 条合法训练查询（内部确定性切分 80%/20% = `19,353 / 4,839` 作为 fit / calibration 角色，仅用于离线选择 hard/soft 画像家族与离线自动开关）；
    - `test_queries`：**3,072** 条公开测试查询（全程隔离，严禁参与任何建图、路由或造表）。
- 用 Faiss `IndexFlatIP`（16 线程分块）计算 `train_queries` 和 `test_queries` 在 2M 底库上的精确 raw-IP `GT100`。

## 3. 全套索引构建与离线成本记录（全部 16 线程串行构建）
1. **冻结 NSG 主图**：沿用仓库现有 `WebVid 2.5M` 的 NSG 构图参数与格式（检查 `indices/webvid2_5m_light_v1_index/acosp_nsg.json.info` 对齐），在线使用 E211 发布的 **SPAN4** raw-IP 内核。
2. **GATE**：在冻结 NSG 上用合法训练查询构建 disjoint GATE 路由模型（与 E255 口径一致）。
3. **冻结 HNSW**：Faiss `IndexHNSWFlat` raw-IP（`M=32, efConstruction=200`）。
4. **RoarGraph (VLDB'24)**：复用 E256 已编译的官方 `test_build_roargraph`（`--dist ip --M_sq 100 --M_pjbp 35 --L_pjpq 500 -T 16`），**仅使用 24,192 条合法训练查询及其精确 GT100 建图**（零测试集泄漏）。记录建图时间、峰值 RSS、图文件大小与查询常驻内存。
5. **Ours（GT10 画像路由 + 单阶段分区拟阵次模 `Greedy32` / `Greedy64`）**：
   - 选 `H=815` 个 QGT 真实 hub，离线构建 GT10 画像（在 20% calibration 集上决定 `hard` 或 `soft`，绝不看测试集！）与 Micro-HNSW 路由器；
   - 在 24,192 条训练查询上记录 L176/192/208 三档真实 K100 漏点，调用 E257 封存单阶段次模贪心编译器生成 `Greedy32`、`Greedy64` 与对照 `Freq64`；
   - 同步为 **GATE** 和 **冻结 HNSW（`HNSW+GT10`）** 分别记录三档训练 K100 漏点并编译各自的 `Greedy64` 补点表（零修改冻结图边）。

## 4. 严格单线程统一评测（对齐 E255–E260）
- 全部正式计时严格 `taskset -c 15` 单线程（`threads=1`，`OMP/OPENBLAS/BLAS/MKL/NUMEXPR=1`），真实 `K=1` 与 `K=100` 分开搜索，每点两遍完整墙钟取算术平均 QPS，两遍返回逐字节一致，计时结束后统一用冻结测试 GT100 计分。
- **主对比（7 臂）**：`NSG`、`GATE`、`HNSW`、`RoarGraph`、`Ours-Route (GT10)`、`Ours-B32 (Greedy32)`、`Ours (Greedy64)`，扫描覆盖工作召回区间的 L / efSearch 网格（K=100 满足参数 ≥ 100）。
- **机制消融与跨路由/跨索引验证**：
  - `Freq64` vs `Greedy64`（记录训练覆盖 $F(T)$、每查询三路重复项、L200 测试净救回与达标 QPS）；
  - `GATE+Greedy64` vs `GATE`；
  - 冻结 `HNSW` vs `HNSW+GT10` vs `HNSW+GT10+Greedy64`（核验 HNSW 文件 SHA-256 前后一致）。
- **系统拆解与零泄漏离线开关（对齐 E258）**：
  - L200 独立分段微秒计时（Route / Main Search / Lookup+Dedup / Score+Merge）；
  - 80%/20% fit/cal 离线校准集计算 `cal_miss_coverage`、`cal_rescues_per_query` 和同延迟预算 $\Delta R_{\mathrm{cal}}$，输出自动开关决策（ENABLE/DISABLE）并与测试集实测表现对照。

## 5. 交付物（放在 `/data/netg/ACSG/entry_method_exploration/20261208_e261_laion2m_authoritative_v1/`）
- `analysis/laion2m_main_points.csv`、`analysis/laion2m_main_targets.csv`（含全部 7 臂 + Freq64 + GATE+Greedy64 + HNSW+GT10+Greedy64 的固定召回门槛 QPS 与加速比）
- `analysis/laion2m_overhead_and_gate.csv`（含 RoarGraph 整图重构 vs 插件更新耗时/内存、L200 在线微秒拆解、80/20 离线开关指标与决策）
- `analysis/laion2m_compiler_mechanism.csv`（Freq64 vs Greedy64 覆盖与去重对比）
- `analysis/fig_laion2m_overview.pdf` & `.png`（英文论文级 2×2 图：K1 主对比、K100 主对比、GATE 2×2 消融、HNSW 插件泛化）
- `report.md`（简洁清晰，不超过 110 行，直接给出核心表格、加速比与明确结论）
- 同步更新 `/data/netg/ACSG/summary.md` 和 `/data/netg/ACSG/s-experiment.md` 顶部索引条目（不覆盖 `paper_assets_20261208/`，待我验收后再统一决定是否并入论文终稿素材包）。
