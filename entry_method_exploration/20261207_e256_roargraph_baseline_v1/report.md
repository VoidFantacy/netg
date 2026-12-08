# E256_roargraph_baseline_v1

RoarGraph 在 4 集完成 381 点、762 个完整批次。在 66 个与 E255 至少一臂共同达标的门槛中，RoarGraph 最快 40 个，E255 最快 26 个。

## E255 代表召回门槛

| 数据集 | K | Recall 目标 | RoarGraph L / 实际 Recall | NSG | GATE | HNSW | RoarGraph | GT10 | GT10+B32 | GT10+Mixed64 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| COCO | 1 | 99.00% | 132 / 99.023% | — | — | 1,955 | 2,977 | — | 2,999 | 3,101 |
| COCO | 100 | 97.00% | 154 / 97.013% | 1,859 | 1,866 | 1,709 | 2,623 | 1,912 | 2,508 | 2,637 |
| Flickr30k | 1 | 99.50% | 85 / 99.544% | 3,117 | 3,052 | 3,042 | 3,269 | 3,178 | 3,681 | 3,574 |
| Flickr30k | 100 | 97.50% | 128 / 97.645% | 2,457 | 2,422 | 1,995 | 2,433 | 2,497 | 2,558 | 2,580 |
| WebVid 2.5M | 1 | 84.00% | 103 / 84.115% | 939 | 935 | 626 | 2,347 | 1,209 | 1,684 | 1,959 |
| WebVid 2.5M | 100 | 75.50% | 138 / 75.775% | 1,256 | 1,251 | 1,127 | 1,851 | 1,484 | 1,616 | 1,703 |
| Yandex first10M | 1 | 92.00% | 124 / 92.220% | 1,816 | 1,889 | 1,538 | 2,448 | 2,187 | 2,134 | 2,083 |
| Yandex first10M | 100 | 90.00% | 256 / 90.254% | 1,227 | 1,345 | 988 | 1,296 | 1,404 | 1,369 | 1,343 |

表中速度单位为 QPS，各方法取最快实测达标点。全部门槛、实际 Recall、L/ef 和成对速度比见[门槛表](analysis/roargraph_vs_e255_targets.csv)。

| 数据集 | 共同达标门槛 | RoarGraph 更快 | Mixed64 更快 | Mixed64 / RoarGraph QPS 范围 |
|---|---:|---:|---:|---:|
| COCO | 12 | 10 | 2 | 0.85–1.04× |
| Flickr30k | 12 | 0 | 12 | 1.02–1.43× |
| WebVid 2.5M | 25 | 24 | 1 | 0.69–1.11× |
| Yandex first10M | 15 | 10 | 5 | 0.78–1.08× |

| 数据集 | K1 实测 Recall 范围 | K100 实测 Recall 范围 | RoarGraph 达标 / 门槛数 |
|---|---:|---:|---:|
| COCO | 39.94%–99.90% | 94.85%–99.82% | 13/13 |
| Flickr30k | 40.49%–100.00% | 96.44%–99.98% | 12/12 |
| WebVid 2.5M | 7.85%–96.22% | 71.09%–94.55% | 25/25 |
| Yandex first10M | 7.68%–98.80% | 77.69%–98.00% | 16/16 |

## 构建与内存

| 数据集 | RoarGraph 整图 s | 建图峰值 MB | 图文件 / 含向量 MB | 查询常驻 MB | B32 生成 s | Mixed64 更新 s | Mixed64 插件 MB |
|---|---:|---:|---:|---:|---:|---:|---:|
| COCO | 10.87 | 369.74 | 12.60 / 254.83 | 272.89 | 6.33 | 30.43† | 6.48 |
| Flickr30k | 4.21 | 210.12 | 5.77 / 70.86 | 85.66 | 6.58 | 25.09 | 6.48 |
| WebVid 2.5M | 628.78 | 7,545.78 | 213.18 / 5,343.42 | 5,447.91 | 10.50 | 56.73† | 6.48 |
| Yandex first10M | 1,718.97 | 17,593.76 | 1,039.34 / 9,039.34 | 9,412.76 | 10.48 | 108.75 | 4.46 |

按上述已记录阶段耗时，COCO、Flickr30k 的 RoarGraph 整图更快。WebVid 2.5M、Yandex first10M 的 Mixed64 冻结图更新更快。

MB 为十进制。B32 为原教师生成加编表。† COCO、WebVid 的 Mixed64 为四档原始教师正文加编表，Flickr30k、Yandex 使用含编表的原阶段墙钟。插件 MB 为 E255 路由和补点表的额外内存。RoarGraph 查询 RSS 含原底库、图、加载后的查询及进程工作区。详见[成本表](analysis/roargraph_overhead.csv)。

## 实验配置

- 官方 RoarGraph `7c9ef95dcb9b`，CMake 3.31.10、GCC 11.4 Release `-Ofast -march=native`，本机支持 AVX-512F/DQ。建图使用官方 `ip` 即 raw-IP MIPS，float32，`M_sq=100, M_pjbp=35, L_pjpq=500, T=16`。
- 每集使用封存 Mixed64 的合法训练查询和 GT100。COCO、Flickr30k 各 20,096 条，WebVid、Yandex 各 24,192 条。训练和 E255 的 3,072 条正式向量逐字节交集均为 0。COCO、Flickr30k 另核源组交集为 0。
- CPU15/T1、raw-IP，独立 K=1/K=100。每批预热 256 条，完整墙钟两遍，ID 和原生分数逐字节一致。E255 六臂采用封存计时。RoarGraph 按固定门槛区间加密 L，各图和训练参数固定。
- 正式包装器沿用原生搜索，修复末邻居越界预取和已对齐向量的重复复制及不匹配释放。建图使用原版官方目标。修改见[补丁](src/search_compat.patch)。

[逐点 CSV](analysis/roargraph_points.csv) · [Recall@1](analysis/fig_roargraph_k1.pdf) · [Recall@100](analysis/fig_roargraph_k100.pdf) · [验收](analysis/audit.json) · [官方实现](https://github.com/matchyc/RoarGraph) · [VLDB 论文](https://www.vldb.org/pvldb/vol17/p2735-chen.pdf)
