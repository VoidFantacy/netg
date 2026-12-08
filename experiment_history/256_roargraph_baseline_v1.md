# E256 RoarGraph 外部跨模态基线

4 集（含 Yandex first10M）真 K1/K100、381 点、762 个 CPU15 单线程完整批次。Mixed64 在与 RoarGraph 共同达标的 64 个 E255 门槛中快 20 个。 对照采用 E255 封存的同物理查询窗、原 raw-IP GT 与固定召回门槛。官方 RoarGraph 用 E245、E243、E251 的同一批合法训练向量与 GT100 重建整图，M_sq=100、M_pjbp=35、L_pjpq=500，16 线程；查询使用官方搜索核和独立完整墙钟计量包装器。

建图整流程与 RSS 实测，冻结图插件成本沿 E255 的原记录。COCO/WebVid 教师正文耗时从 E245/E243 封存日志补入，新旧成本口径逐列保存。两遍原生 ID 和分数逐字节核验，训练与正式向量精确交集为 0。

[结果](../entry_method_exploration/20261207_e256_roargraph_baseline_v1/report.md) · [协议](../entry_method_exploration/20261207_e256_roargraph_baseline_v1/protocol.md) · [验收](../entry_method_exploration/20261207_e256_roargraph_baseline_v1/analysis/audit.json) · [封存](../entry_method_exploration/20261207_e256_roargraph_baseline_v1/seal.json)
