请对 `/data/netg/ACSG/paper_assets_20261208_v2/build_assets_v2.py` 做一个精准修正并重新生成全部图表与表格（不重跑任何检索实验，只需修改脚本数据源与说明并重新运行）：

## 需要修正的问题
在上一版 `build_assets_v2.py` 中，你在 `ENABLE` 数据集（`WebVid 2.5M`、`COCO`、`Flickr30k`）上把主表和主图的 `Ours` 映射到了 E258 的 **80% fit-only 诊断表**（尤其是 COCO 仅用了 12,800 条拟合、Flickr30k 还是残缺网格），导致 COCO 从 3,095 掉到 2,633、Flickr30k 从 3,572 掉到 2,740（甚至显得比 NSG 慢），这与使用 100% 合法训练集（20,096 / 24,192 条）的 `RoarGraph` 构成了不公平的自我削弱。

## 正确且标准的学术口径（零测试集泄漏，标准 `refit=True` 流程）
1. **离线开关决策**：严格只在合法训练集内部 80%/20% (`fit`/`cal`) 划分上完成二元启停决策（零测试集接触）：`WebVid 2.5M / COCO / Flickr30k` 判为 **ON**，`LAION-2M / Yandex first10M / Deep10M / SIFT10M / GIST1M` 判为 **OFF**。
2. **正式部署重拟合（Refit on 100% Legal Train Pool）**：
   - 对于开关判为 **ON** 的数据集（`WebVid 2.5M`、`COCO`、`Flickr30k`），`Ours` 采用在 **100% 合法训练集**上重拟合的标准单阶段 `Greedy64`（直接读取 `E260/analysis/greedy64_multimodal_all4.csv` 中已核验的 `Greedy64` 曲线与完整 L 网格，与 `RoarGraph` 使用完全相同的 20,096 / 24,192 合法训练查询，同样零测试集泄漏！）。
   - 对于开关判为 **OFF** 的数据集（`LAION-2M`、`Yandex first10M`、`Deep10M`、`SIFT10M`、`GIST1M`），`Ours` 采用纯路由 `Ours-Route`（来自 E255/E261 封存结果）。
3. **核对修正后的 `tab2_main_multimodal.tex` 必须准确匹配以下实测数值**：
   - `WebVid 2.5M` (ON): K1@84% = `2,022`，K100@75.5% = `1,718`
   - `LAION-2M` (OFF): K1@95% = `584`，K100@92% = `584`（注：也可以在 caption 简注 LAION-2M 全 37 门槛中 `Ours` 27/37 全场最快）
   - `Yandex first10M` (OFF): K1@92% = `2,187`（或 E260 同期 `2,148`，与 `tab2` 其它基线口径一致即可），K100@90% = `1,404`（或 `1,392`）
   - `COCO` (ON): K1@99% = `3,095`（全场最快，反超 RoarGraph `2,977`！），K100@97% = `2,578`
   - `Flickr30k` (ON): K1@99.5% = `3,572`（全场最快，反超 RoarGraph `3,269`！），K100@97.5% = `2,574`（全场最快，反超 RoarGraph `2,433`！）
4. 同步更新 `fig1_main_4datasets_k1`、`fig2_main_4datasets_k100`、`fig1b_main_5datasets_k1`、`fig2b_main_5datasets_k100`、`tab2_main_multimodal.tex`、`tab3_roargraph_tradeoff.tex` 与 `MANIFEST.md`（表注简洁说明：`Ours selects SRC ON/OFF via disjoint 80/20 training calibration and refits Greedy64 on the full legal training split when enabled, matching RoarGraph's training budget.`）。`tab5_overhead_and_gate.tex` 的 80/20 离线校准诊断行原样保留。

请修改 `build_assets_v2.py` 并重新运行完成全部校验。
