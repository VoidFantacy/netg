请参考上一次成功发布流程 `/data/netg/publication-20261124-transfer/`，把本轮完成的 `E255`–`E261` 全部研究成果与终版论文素材整理并安全推送到远端 GitHub 仓库 **`VoidFantacy/netg`**（remote `voidfantacy`，分支 **`research/state-20261002`**）。

## 1. 整理与纳入范围（只放干净、轻量、可读、可复现的科研与论文资产）
必须纳入以下新增/更新内容：
1. 根目录同步文档：`summary.md`、`spec.md`、`s-target.md`、`s-experiment.md` 以及对应的 `experiment_history/` 新卡片（若有更新）。
2. **终版论文素材包（重点）**：`/data/netg/ACSG/paper_assets_20261208_v2/` 全部内容（`build_assets_v2.py`、`MANIFEST.md`、`figures/*.pdf` & `*.png`、`tables/*.tex`），并在该目录下确保有清晰的 `README.md` 索引方便直接在 GitHub 网页浏览图表与表格。
3. **`E255`–`E261` 实验核心科研与复现文件**：每个实验目录（`20261207_e255_*`、`20261207_e256_*`、`20261208_e257_*`、`20261208_e258_*`、`20261208_e259_*`、`20261208_e260_*`、`20261208_e261_*`）中的：
   - `protocol.md`、`report.md`、`seal.json`、`inputs.json`、`execution_freeze.json`（及小体积 JSON 审计/收据）
   - `src/`、`scripts/`、`configs/`（代码与配置）
   - `analysis/` 下的 CSV、JSON、PDF、PNG（排除大于 10 MB 的单个大 CSV）
4. `overnight_handoff/20261207_v1/` 下的任务书 `.md` 与 `runner.sh`（不包含庞大的 `.log` 运行日志）。

## 2. 严格排除规则（严禁推送大文件、二进制与敏感信息）
- 严禁上传任何底库向量、图索引、原始返回包、编译产物、第三方仓库副本与临时文件：排除 `*.faiss`、`*.fbin`、`*.ibin`、`*.npy`、`*.bin`、`*.i32`、`*.f32`、`*.u8`、`*.u64`、`*.a`、`*.o`、`*.so`、`*.tar*`、`*.zst`、`*.gz`、`bin/`、`indices/`、`models/`、`data/`、`results/`、`third_party/`、`upstream_build/`、`tmp/`、`downloads/`、`raw/`、`logs/`、`*.log`。
- **硬性单文件体积限制**：任何单个上传文件不得超过 **10 MB**，提交前脚本强制校验。
- 严禁包含任何 token、密钥或本地敏感路径凭据；中转工作区放在 `/data/netg/publication-20261208-transfer/`（严禁写 `/root`）。

## 3. 推送与验证
- 沿用 `/data/netg/publication-20261124-transfer/` 的安全方式（不破坏本地工作区，不覆盖远端历史，以远端 `research/state-20261002` 最新 commit 为父节点创建新提交），commit message 为：
  `research: publish ACSG E255-E261 baselines, ablations, LAION-2M, HNSW plugin, and v2 paper assets`
- 推送并核验远端分支已更新到新 commit，将结果写入 `/data/netg/publication-20261208-transfer/publication_receipt.json`，包含：
  - `commit_url`
  - `branch_url`（`https://github.com/VoidFantacy/netg/tree/research/state-20261002`）
  - `paper_assets_url`（`https://github.com/VoidFantacy/netg/tree/research/state-20261002/paper_assets_20261208_v2`）
  - 上传文件总数与总字节数。
- 若遇到 GitHub 认证/token 缺失或推送权限阻塞，请立即如实汇报精确错误并停止，切勿重试死循环。
