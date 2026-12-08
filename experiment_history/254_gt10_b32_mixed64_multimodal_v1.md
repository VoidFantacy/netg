# E254 四套多模态数据的三方法同期比较

沿用 E251 的 COCO、Flickr30k、WebVid 2.5M 和 Yandex 官方前 10M，冻结原始内积、底库、图、GT10 路由、B32 和 Mixed64。每集 3,072 条公开查询，保留全部 155 个数据集/K/L 配置。真 K1 和 K100 各自搜索。三方法 465 点，CPU15 单线程各两遍，共 930 批。三臂随 L 轮转，第二遍逆序。三臂均以同一 SPAN4 主搜索运行。

正式墙钟合计 1,400.68 秒。全部计时结束后统一评分。每点两遍原生包一致，B32 和 Mixed64 合计 310 个测点与 E251 的 ID、原距离、入口和画像分数逐字节相同。独立资格共 119,040 条配置级查询。

相对纯 GT10，Mixed64 同 L 召回升 154/155、持平 1，八个数据集/K 场景的同 L QPS 中位数均下降。59 个双边达标门槛有 45 个 Mixed64 更快，45 个慢遍仍快于 GT10 快遍。COCO、Flickr30k、WebVid 的 44 个共同达标目标均更快，Yandex 为 1/15。代表目标为同一门槛上各自最快的真实测点，实际召回及 L 均载于数据表。

| 数据集 | K | 召回门槛 | 纯 GT10 L | Mixed64 L | Mixed64 达标 QPS 变化 |
| --- | ---: | ---: | ---: | ---: | ---: |
| WebVid | 1 | 84% | 320 | 176 | +61.58% |
| WebVid | 100 | 75.5% | 256 | 204 | +14.85% |
| COCO | 100 | 97% | 320 | 196 | +38.39% |
| Flickr30k | 100 | 97.5% | 216 | 192 | +3.52% |
| Yandex | 100 | 90% | 240 | 240 | −3.65% |

COCO 的 K1 99% 门槛，Mixed64 在 L160 得到 99.0234% 和 3,267.8 QPS。纯 GT10 在本轮网格中未达标。论文正文可直接讲 GT10 与 Mixed64，保留 B32 实测作为消融。本轮仅比较固定 GT10 路由下的补点增量。

[协议](../entry_method_exploration/20261124_gt10_b32_mixed64_multimodal_v1/protocol.md) · [完整报告](../entry_method_exploration/20261124_gt10_b32_mixed64_multimodal_v1/report.md) · [逐点](../entry_method_exploration/20261124_gt10_b32_mixed64_multimodal_v1/analysis/points.csv) · [预设门槛](../entry_method_exploration/20261124_gt10_b32_mixed64_multimodal_v1/analysis/targets.csv) · [论文双曲线 K1](../entry_method_exploration/20261124_gt10_b32_mixed64_multimodal_v1/analysis/recall_qps_paper_k1.svg) · [论文双曲线 K100](../entry_method_exploration/20261124_gt10_b32_mixed64_multimodal_v1/analysis/recall_qps_paper_k100.svg) · [封存](../entry_method_exploration/20261124_gt10_b32_mixed64_multimodal_v1/seal.json)
