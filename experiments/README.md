# 实验采集与汇总工具

本目录只提供采集工具、空白清单和可离线验证的统计逻辑，不包含已完成的 Go2 实机实验数据。正式实验输出须保留原始文件、运行时间和 SHA-256。

## 文件

| 文件 | 用途 |
|---|---|
| `experiment_records_TEMPLATE.csv` | 用户要求格式的六列汇总模板，含四组各 13 项指标；复制为 `experiment_metrics.csv` 后由真实结果填写 |
| `run_manifest_TEMPLATE.json` | 单轮环境、地图、路线、监控文件与备注清单 |
| `collect_environment.py` | 记录内核、OS、CPU 拓扑、cgroup、Git 版本与关键文件散列 |
| `collect_cgroup_cpu.py` | 周期采样各组 `cpu.stat`，输出单核当量与整机 CPU 占比 |
| `nav2_goal_runner.py` | 发送一次 `NavigateToPose` 目标并记录接受、完成、超时与持续时间 |
| `summarize_metrics.py` | 将长表原始样本汇总为六列表格及含 P50/P95/P99 的扩展表 |
| `tests/` | 不依赖 ROS 2 或真实 cgroup 的离线测试 |

## 离线验证

```bash
python3 -m unittest discover -s experiments/tests -v
python3 experiments/collect_environment.py --output /tmp/environment_snapshot.json
python3 experiments/nav2_goal_runner.py \
  --x 1.0 --y 2.0 --yaw-deg 90 \
  --run-label dry-run \
  --output /tmp/goal_dry_run.csv \
  --dry-run
```

最后一条只验证参数与 CSV 输出，不连接 ROS 2，也不代表目标可以到达。

## 单轮建议流程

在目标 Ubuntu 主机、正式启动 Nav2 前记录环境：

```bash
python3 experiments/collect_environment.py \
  --output "data/<run_id>/environment_snapshot.json" \
  --hash-file src/go2_navigation2/config/nav2_params.yaml \
  --hash-file src/go2_navigation2/maps/my_room.yaml \
  --hash-file src/go2_navigation2/maps/my_room.pgm
```

导航稳定后并行启动探针、CPU 采样与目标客户端：

```bash
python3 system_layer/monitor/latency_probe.py \
  --duration 180 \
  --output data/<run_id>/amcl_cmd_vel_summary.csv \
  --summary-json data/<run_id>/amcl_cmd_vel_summary.json

python3 experiments/collect_cgroup_cpu.py \
  --duration 180 \
  --interval 1 \
  --output data/<run_id>/cgroup_cpu.csv

python3 experiments/nav2_goal_runner.py \
  --x <GOAL_X> --y <GOAL_Y> --yaw-deg <GOAL_YAW_DEG> \
  --run-label <GROUP>-r<INDEX> \
  --notes "<SCENE>;<cgroup/scheduler configuration>" \
  --output data/<run_id>/goal_result.csv
```

需要测控制器原始输出时，把探针命令的 `--control-topic` 改为 `/cmd_vel_nav`，输出到另一个文件名；不要把 15 Hz 控制器输出与 20 Hz 平滑/桥接输出混在同一个指标 ID 中。

每次探针窗口完成后调用降级控制器：

```bash
sudo python3 system_layer/scheduler/degrade_controller.py \
  --report data/<run_id>/amcl_cmd_vel_summary.json \
  --cgroup-root /sys/fs/cgroup \
  --state-file /run/go2_aios/degrade_state.json \
  --max-age-seconds 300 \
  --json
```

多窗口实验使用 `system_layer/runtime/degrade_loop.py`，它会逐窗调用探针与控制器，把每次结果追加到 `degrade_events.csv`，并保存窗口报告与子进程 stdout/stderr。先加 `--dry-run` 验证采集和事件链，再移除它执行真实权重动作。当前控制器默认读取共享配置的 `250 ms` 触发线、`180 ms` 恢复线、连续 3 次恢复与 `0.5` 比例因子；这些值必须在 Baseline 标定后修改。

## 原始长表与汇总

`summarize_metrics.py` 接受如下 UTF-8 长表：

```csv
run_id,group,metric,value,unit,notes
Baseline-r1,Baseline,amcl_pose_header_age_ms,待实测,ms,场景=P
Baseline-r2,Baseline,amcl_pose_header_age_ms,待实测,ms,场景=P
```

非数值行会被跳过并计数，不会填入 0。配置后的命令为：

```bash
python3 experiments/summarize_metrics.py data/raw_metrics.csv \
  --summary-zh experiment_metrics.csv \
  --summary-extended experiment_metrics_extended.csv
```

百分位使用排序样本上的线性插值；`latency_probe.py` 使用 nearest-rank 法。报告必须注明所用算法，不应比较两个不同算法的 P95 而不说明。导航完成时间是每轮一个样本，应直接报告三轮值与成功/失败状态，不能把一次消息样本数写成导航重复数。

汇总模板中的 `controller_output_period_error_ms` 与 `cmd_vel_output_period_error_ms` 必须分别对应 ROS graph 确认后的控制话题；`memory_peak_mib`、`platform_power_mean_w` 在目标平台缺少稳定接口时填 `NA`，不要用估算值补齐。降级触发次数与恢复时间来自控制器输出的事件日志，不能只根据最终权重反推。

## 安全与失败记录

- 先完成 `setup_groups.sh --dry-run` 与 `attach_pids.sh --dry-run`，再显式应用。
- `degrade_controller.py` 只写 `cpu.weight`，不写 `cpu.max`；仍应核对动作前后值并保留 `/proc/<tid>/sched`。
- 导航失败、超时、人工接管和系统重启都必须保留。超时记录会尝试取消目标，但取消是否成功以真实 `goal_status` 为准。
- 结束实验前确认 `opportunistic/cpu.weight` 恢复为原值，并保存最终 cgroup、线程与调度状态回读。
