# 本地验证记录

验证日期：2026-12-16（Asia/Shanghai）

本记录只覆盖当前 Windows 工作区可执行的离线检查、文档生成与版面检查，不等同于 Go2 EDU / Linux 真机验证。

## 已通过

- `system_layer/tests/`：30 项测试通过，覆盖调度策略回退、路径逃逸保护、AMCL 统计口径、权重缩放/恢复、写入失败重试、中断状态恢复、Linux 预检判定、线程映射解析，以及真实控制器的多窗口触发/恢复与 dry-run 不写 cgroup。
- `experiments/tests/`：5 项测试通过，覆盖 `cpu.stat` 解析、线性插值百分位、非数值跳过、目标姿态四元数转换与 `NavigateToPose` 离线记录。
- Python `compileall`：`system_layer/`、`experiments/`、`tools/` 全部通过。
- Shell：`setup_groups.sh` 与 `attach_pids.sh` 通过 `bash -n`；`setup_groups.sh --dry-run` 输出三个组的预期操作，未触碰 cgroup。
- preflight：Windows 执行时只读返回 `exit=1` 并记录 Linux/cgroup/ROS 缺失，没有把非目标主机误报为可部署。
- JSON：`task_policy.json`、`run_manifest_TEMPLATE.json` 与 PPT 验证回执均通过解析。
- CSV：`experiment_records_TEMPLATE.csv` 表头精确为 `组别,指标,均值,P95,样本数,备注`，四组各 13 项、共 52 行待实测记录。
- Git：审计基线 1 次提交，首批集成新增 8 个主题提交，随后状态刷新与可执行入口修订继续累加；初赛数量门槛已满足，决赛前仍需形成真实新增提交。
- 技术方案书：`technical_proposal_draft_v0.1.pdf` 为 A4、8 页；逐页渲染检查未见文字裁切、重叠或表格越界。
- PPT：`AIOS_PPT_draft_v0.1.pptx` 为 12 页；Artifact Tool 包完整性、12 页布局/字体/讲者备注检查与首次导入均通过，12 张预览均已检查并修复重叠问题。
- PPT 伴生 PDF：`AIOS_PPT_draft_v0.1.pdf` 为 12 页、16:9，由最终预览生成并抽页复核。
- Ubuntu CI：`.github/workflows/ci.yml` 覆盖两套单元测试、Python 编译、Shell dry-run、JSON/CSV 模板和 PDF/PPTX 结构检查；不执行 sudo、cgroup 写入或 ROS 2。2026-12-16 的 `ubuntu-22.04` 运行 [49761071457](https://github.com/Chilli-qwe/go2-nav2-amcl/actions/runs/49761071457) 全部步骤通过。

## 尚未通过 / 尚未执行

- 未在 Go2 EDU 或任意 Linux 目标机上执行真实 cgroup v2 写入、`attach_pids.sh` 迁入和 `SCHED_FIFO` 操作。
- 未确认 AMCL/controller 的真实回调 TID、DDS/TF/executor 线程归属或 8 核物理拓扑。
- 未运行 Baseline、仅隔离、隔离+优先级或完整方案导航实验；结果 PDF/PPT 中所有数值字段仍为“待实测”或 `X/Y`。
- 未完成轻量 AI 模型部署、RK3588 优化或推理指标采集。
- 未核对 FishPlusDragon 上游对全部源码和机器人模型的授权；不得把本包当成已补齐许可证的最终仓库。
- 当前环境没有用 Microsoft PowerPoint 桌面端手工编辑验证；PPTX 已通过 Artifact Tool 首次导入与自动版面检查。

## 交付文件 SHA-256

```text
0E049D2B91517E007AB0A5BD3A885E668CE1B2647E57CDB86ACE46A64ECECAEF  output/technical_proposal_draft_v0.1.pdf
7FD0ECA98A25BB6B087EBA930E6D7F3402373A18E584C9CB57C893D163FDEC40  output/AIOS_PPT_draft_v0.1.pptx
9B8F300E206CD1AF3CB07E491CB716AE05E0262AF64A478BF0B7B8085A84F3A2  output/AIOS_PPT_draft_v0.1.pdf
```

正式实验完成后，应替换“待实测”内容并重新生成文档，同时更新本文件中的散列。
