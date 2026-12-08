请执行论文外部跨模态强基线对比实验（命名为 `E256_roargraph_baseline_v1`），将 VLDB'24 代表作 **RoarGraph** 与已完成验收的 `E255` 多模态主实验严格对齐比较。请全程自主完成，保持输出简洁、以表格与 CSV 为主，不要写冗长免责叠甲。

## 1. 源码获取与编译
- 克隆官方仓库 `https://github.com/matchyc/RoarGraph` 到 `/data/netg/ACSG/third_party/RoarGraph`（严禁放 `/root`）。
- 注意：`/data/netg/ACSG/.venv_cpu/bin` 下已有 `cmake 3.31.10`，编译时将其加入 `PATH`。
- 检查本机 CPU 指令集（`lscpu`），确保 Release 编译参数与本机兼容（避免非法指令崩溃）。若原仓库自带某些依赖/子模块或小编译兼容问题（如头文件缺失、GCC 版本差异、AVX512 宏），允许做最小编译适配并在报告中如实注明；仅在确认无法解决的硬阻塞时停止并简洁报出精确错误。

## 2. 数据集与严格公平对齐
- **优先级顺序**：
  1. 必须完成 3 套核心多模态数据集：`COCO`、`Flickr30k`、`WebVid 2.5M`。
  2. 随后尝试 `Yandex first10M`：若建图预计耗时 > 60 分钟或峰值内存 > 95 GB，则安全中止该集并在报告中记录实测/估算成本，优先交付前 3 集完整结果。
- **绝对禁止测试集泄漏**：
  - RoarGraph 的二分图投影构建必须只使用与我们 `GT10+Mixed64`（E243/E245/E251）一致的合法训练查询集（及对应的训练 GT / 真实底库），严禁把 3,072 条公开测试查询或其 GT 暴露给 RoarGraph 建图。
  - 按 RoarGraph 官方论文/仓库推荐的跨模态 MIPS/IP 参数建图（同时在报告中精确记录所用超参 `M_sq`、`M_pjbp`、`L_pjpq` 等）。
- **评测口径完全对齐 E255**：
  - 使用与 E255 完全相同的 3,072 条公开测试查询物理行、raw-IP（RoarGraph `mips` 模式）、真实 `K=1` 和 `K=100` 分开搜索。
  - 严格 `taskset -c 15` 单线程（`threads=1`，`OMP/OPENBLAS/BLAS/MKL/NUMEXPR=1`），每点两遍正式完整墙钟取算术平均 QPS，两遍返回逐字一致。
  - 扫描 RoarGraph 搜索队列长度 `L_search`（K=100 满足 `L_search >= 100`），充分覆盖与 E255 对应的 Recall@1 和 Recall@100 区间。
- **完整记录系统与离线构建成本**（用于二维权衡：重构整张图 vs 冻结图插件）：
  - 离线建图线程数（16 线程）、精确建图耗时（秒，含投影与图构建全流程）、建图峰值 RSS（MB）、落盘索引体积（MB）、查询期常驻内存（MB）。
  - 与 E255 的 `analysis/index_overhead.csv` 中我方冻结图插件更新耗时/内存做并列对比。

## 3. 硬性存储与纪律约束
- 根目录 `/` 仅剩约 8.5 GB，所有新索引、临时格式转换文件（如 `.fbin`）、日志和产物必须放在 `/data/netg/ACSG/entry_method_exploration/20261207_e256_roargraph_baseline_v1/` 下（`TMPDIR` 也在 `/data` 下），严禁向 `/root` 写大文件。
- 评测完成后，如果生成的临时格式副本（例如仅用于转换给 RoarGraph 的重复 base 向量拷贝）占用大量磁盘且可由原数据重算，保留 RoarGraph 最终索引及完整结果包，可清理冗余中间拷贝以保持 `/data` 充裕空间。
- 严禁修改 E255 及历史 seal/manifest/生产代码。

## 4. 交付物（全部放在 `/data/netg/ACSG/entry_method_exploration/20261207_e256_roargraph_baseline_v1/`）
- `analysis/roargraph_points.csv`（列：`dataset,metric,method,K,param_L,recall,qps_mean,qps_r1,qps_r2`）
- `analysis/roargraph_vs_e255_targets.csv`（对齐 E255 的预设固定召回门槛，同表对比 `NSG / GATE / HNSW / RoarGraph / GT10 / GT10+B32 / GT10+Mixed64` 的最快达标参数、实际 Recall、QPS 及加速比）
- `analysis/roargraph_overhead.csv`（并列对比 RoarGraph 整图构建时间/峰值内存/索引大小 vs 我方冻结图插件的构建时间/额外内存）
- `analysis/fig_roargraph_k1.pdf` & `.png`、`analysis/fig_roargraph_k100.pdf` & `.png`（英文论文级矢量图，清晰对比 RoarGraph 与 E255 各曲线）
- `report.md`（简洁清晰，不超过 100 行，给出核心数据表、QPS 与构建成本二维对比结论和超参记录；不要写冗长免责声明）
- 同步更新 `/data/netg/ACSG/summary.md` 和 `/data/netg/ACSG/s-experiment.md` 的顶部索引条目（各 1 段简明记录即可）。
