# E260 单阶段 Greedy64 与论文素材

沿 E251/E254/E255 冻结 Flickr30k 与 Yandex first10M 的底库、图、画像、查询物理行和真 K1/K100 网格。E251 合法完整训练向量与 GT 重核，三档实际主返回重建漏点与旧 token 逐字一致。仅以 E257 原编译器从空表构造 Freq64 和 Greedy64。独立复算全部新贪心动作。Freq64 用于离线覆盖和去重。

按原 CPU15 单线程完整墙钟，轮换 GT10、Mixed64、Greedy64 并逆序复测。207 点、414 批。原生两遍一致，138 个控制点四字段匹配 E255。计时结束后按公开 GT 真 K 评分。

Flickr30k 对纯 GT10 更快 12/12（慢遍仍快 12），对 Mixed64 更快 9/12（慢遍仍快 7）；Yandex first10M 对纯 GT10 更快 1/15（慢遍仍快 1），对 Mixed64 更快 8/15（慢遍仍快 3）。四集主方法统一为单阶段 Greedy64。半近似比对应离线训练事件覆盖目标。现行生产入口沿原合同。

[协议](protocol.md) · [执行冻结](execution_freeze.json) · [核验](analysis/audit.json) · [结果](report.md) · [论文素材](../../paper_assets_20261208/MANIFEST.md)
