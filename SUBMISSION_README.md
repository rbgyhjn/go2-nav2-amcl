# 2026 操作系统设计赛 proj4 提交包

本目录把“Go2 建图/定位/导航已跑通”的既有成果，与拟申请 proj4 系统层贡献严格分开。

## 先看结论

- 审计基线 `rbgyhjn/go2-nav2-amcl@8a022d5` 只有 1 次提交且尚无系统调度代码；本 fork 首批新增 8 个主题提交并持续做入口与状态修订，已合入候选系统层，但仍没有真机实验数据或调度收益结论。
- 当前可由文件差异证明的基线增量仅为 Nav2 launch 接入、参数调整、示例地图与文档。
- 本 fork 已合入 `system_layer/` 候选实现、实验工具、来源证据与方案草稿；仍需完成真机测试、补齐 AI 交互记录和许可确认。
- 所有尚未测量的数字均保持空白或标为“待实测”。任何情况下都不要用目标值、预填值或示意值替代真实实验记录。

## 目录

| 路径 | 内容 |
|---|---|
| `docs/` | 增量边界、架构、实验设计、技术方案书正文、PPT/视频脚本与提交清单 |
| `system_layer/` | cgroup v2、CPU affinity、只读预检、线程映射、调度策略、窗口降级循环、延迟探针和离线测试 |
| `experiments/` | 实验 CSV/清单模板、环境快照、cgroup CPU 采集与汇总脚本 |
| `provenance/` | 上游差异证据、第三方声明、AI 使用记录模板 |
| `output/` | `technical_proposal_draft_v0.1.pdf`、`AIOS_PPT_draft_v0.1.pptx` 与同名 PDF 预览；均为待实测审阅稿 |
| `tools/` | 方案书与 12 页 PPT 的可复现生成脚本 |
| `.github/` | Ubuntu 离线 CI 与验证边界说明 |

## 最短自检

在仓库根目录运行：

```bash
python3 -m unittest discover -s system_layer/tests -v
python3 -m unittest discover -s experiments/tests -v
python3 -m py_compile \
  system_layer/preflight/preflight.py \
  system_layer/preflight/thread_map.py \
  system_layer/runtime/degrade_loop.py \
  system_layer/scheduler/priority_manager.py \
  system_layer/scheduler/degrade_controller.py \
  system_layer/monitor/latency_probe.py \
  experiments/collect_environment.py \
  experiments/collect_cgroup_cpu.py \
  experiments/nav2_goal_runner.py \
  experiments/summarize_metrics.py
bash -n system_layer/cgroup/setup_groups.sh
bash -n system_layer/cgroup/attach_pids.sh
```

## 从 fork 复现系统层的最小步骤

仓库保留上游来源与提交链，可直接克隆本 fork：

```bash
git clone https://github.com/Chilli-qwe/go2-nav2-amcl.git
cd go2-nav2-amcl
source /opt/ros/humble/setup.bash
python3 -m unittest discover -s system_layer/tests -v
ros2 launch go2_navigation2 go2_nav2.launch.py
```

真机启动、任务迁移、探针与降级命令见 [`system_layer/README.md`](system_layer/README.md)。不要在前述步骤尚未完成、日志与 CSV 尚未归档时，把“候选骨架”写成“已验证系统”。
