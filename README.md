# Project 1 · SparseProfileRepair（LLVM BOLT 稀疏分支 Profile 修复与防误分裂优化）

- **代码补丁**：[patches/project1.patch](patches/project1.patch)
- **设计文档**：[docs/DESIGN.md](docs/DESIGN.md) · [docs/DESIGN.pdf](docs/DESIGN.pdf)
- **Docker 镜像**：[Release v1.0 (`project1-bolt-image.tar.gz`)](https://github.com/19868/sysopt-bolt-sparse-profile-repair/releases/tag/v1.0)（由于预构建镜像压缩包约 191 MiB 超过 GitHub 单文件 100 MiB 限制，已附于 Release `v1.0`，下载至 `artifacts/project1-bolt-image.tar.gz` 后即可离线校验与导入）
- **文件校验与验收日志**：[artifacts/SHA256SUMS](artifacts/SHA256SUMS) · [results/delivery/docker-full.log](results/delivery/docker-full.log)

## 1. 项目简介

基于 LLVM BOLT 主线提交 `d3f567d2f1decfc82340d0a2ec796329d63489e9`（2026-12-05），实现了一个默认关闭的新优化 Pass —— **SparseProfileRepair**（`--repair-sparse-profile`）。

针对已匹配但存在局部丢边的稀疏 `PF_BRANCH` Profile，该优化依次执行**函数级异常门控**、**无方向偏见的双侧桥接与双向补边**以及**带热回流和热区预算约束的选择性防误分裂**：
- 在 SQLite、Lua、Zstd 三个真实负载的完整 Profile 与无 Profile 对照下，均实现零修复、零保护且开关前后 ELF 字节完全一致；
- 在 25%/40% 源块掩蔽下相对稀疏基线在主要场景取得稳定加速（SQLite 最高达 -3.00%）；
- 在 Edge-Drop 25% 取证实验中，相对主线 `--infer-fall-throughs` 将 SQLite 和 Lua 的错向补边分别减少 **95.80%** 与 **93.55%**。

## 2. Docker 一键验证

在 Linux x86-64 或启用 Docker 的 WSL2 环境中，于项目根目录执行：

```bash
# 如尚未下载预构建镜像压缩包，可从 Release 获取并校验
curl -L -o artifacts/project1-bolt-image.tar.gz \
  https://github.com/19868/sysopt-bolt-sparse-profile-repair/releases/download/v1.0/project1-bolt-image.tar.gz
sha256sum -c artifacts/SHA256SUMS

# 导入并在断网环境下运行完整验收
docker load -i artifacts/project1-bolt-image.tar.gz
docker run --rm --network none project1-bolt:sparse-profile-repair
```

- 默认执行 LLVM 回归测试、三负载 Full / 无 Profile 开关一致校验、错向边取证及每个负载 5 轮随机交错计时（冷启动约 2 分半）。
- 附加 `--quick` 运行 1 轮快速验证（约 1 分 20 秒）；附加 `--repeats 15` 可指定 15 轮计时。
- 如需在宿主机留存运行日志，可挂载卷：`-v $(pwd)/out:/opt/project1/results`。
- 容器全程在 `--network none` 断网环境下运行，无需特权或硬件 `perf` 权限。

## 3. 补丁应用与 BOLT 直接调用

在基线 `d3f567d2f1decfc82340d0a2ec796329d63489e9` 对应的 `llvm-project` 源码根目录下检查并应用补丁：

```bash
git apply --check patches/project1.patch
git apply patches/project1.patch
```

编译得到 `llvm-bolt` 后，对保留重定位（`-Wl,-q`）的 ELF 与匹配分支 Profile 开启优化：

```bash
llvm-bolt --repair-sparse-profile ./app --data ./app.fdata \
  --reorder-blocks=ext-tsp --reorder-functions=cdsort \
  --split-functions --split-strategy=profile2 -o ./app.bolt
```

## 4. 目录说明

- `patches/project1.patch`：唯一代码补丁（含 `SparseProfileRepair.h/.cpp`、Pass 注册与 `bolt/test/X86/sparse-profile-repair.s` 回归测试）。
- `docs/DESIGN.md` / `docs/DESIGN.pdf`：完整设计文档（问题描述、优化设计、实现细节、实验验证与局限性）。
- `Dockerfile` 与 `scripts/verify_delivery.py`：镜像构建配方与容器内验证入口脚本（编译好的 `llvm-bolt`、LLVM 工具及测试负载均已打包封入预构建镜像）。
- `results/delivery/`：纯净容器断网验收的终端日志与 JSON 汇总。
- `artifacts/SHA256SUMS`：提交目录全部关键文件的 SHA-256 校验值。
