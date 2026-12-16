# Go2 Edge AIOS 系统层骨架

本目录是提交包中的**候选系统层实现**。它面向 8 核 Go2 EDU 主机，把 Nav2 导航任务划分为核心实时链路、非核心但必需任务与可机会执行任务，并提供轻量的 `cgroup v2 + cpuset + CPU 权重 + 调度策略 + 降级` 机制。

当前验证边界：

- 已完成：纯 Python 离线单元测试、CLI 参数与 JSON 配置检查、Shell 语法检查和 `--dry-run` 检查。
- 尚未完成：Linux 真机 `cgroup` 写入、真实 AMCL/controller TID 识别、带权限的 `SCHED_FIFO` 实测、Go2 EDU 导航对照实验。
- 因而在任何正式文档中，本目录均应表述为“候选实现/待真机验证”，不能写成“已在真机取得收益”。

## 文件与职责

| 文件 | 职责 | proj4 对应点 |
|---|---|---|
| `cgroup/setup_groups.sh` | 创建 `go2_aios/{core,essential,opportunistic}`，设置 `cpuset.cpus` 与 `cpu.weight` | 资源与任务协同调度、硬件适配基础 |
| `cgroup/attach_pids.sh` | 按显式 PID、精确 `comm` 或命令行片段把整进程迁入组 | 任务分类与资源隔离 |
| `config/task_policy.json` | 保存 CPU 分组、预期调度策略、失败降级和阈值假设 | 策略与参数单一来源 |
| `preflight/preflight.py` | 只读检查 Linux、cgroup v2、CPU、ROS 2/Nav2 与权限，输出可归档 JSON | 部署前置验证 |
| `preflight/thread_map.py` | 只读导出 PID/TID、cgroup、Cpus_allowed、调度策略、切换次数与 WCHAN | 线程归属与失败排查 |
| `scheduler/priority_manager.py` | 对显式 TID 应用并核验 `SCHED_FIFO/SCHED_OTHER`；失败时记录 warning 并降级 | 实时性敏感链路保障 |
| `scheduler/degrade_controller.py` | AMCL 到时间隔 P95 越界时将可机会组 `cpu.weight` 减半；恢复窗口后写回原值 | 闭环监测与可逆降级 |
| `monitor/latency_probe.py` | 订阅 `/amcl_pose` 与 `/cmd_vel`，或读取离线 CSV，输出 P50/P95/P99、周期标准差与最大偏差 | 低开销观测与实验证据 |
| `runtime/degrade_loop.py` | 按固定窗口串联探针与降级控制器，追加事件 CSV 并保留子进程日志 | 有限闭环执行与审计 |
| `tests/` | 覆盖策略回退、权重可逆转、崩溃恢复、探针统计、预检、线程映射与窗口编排 | 可验证性 |

## 为什么当前不写 `SCHED_DEADLINE`

Go2/ROS 2 默认 executor 并不保证把 AMCL 更新或局部控制回调隔离到可预测的线程，且目前没有每个回调的实测 `WCET`、周期与保留带宽数据。没有这些证据时设置 `SCHED_DEADLINE` 很容易造成 deadline miss 或任务被限流。因此本骨架先使用：

- `cpuset` 作保守的核间分区；
- `cpu.weight` 调节同核竞争时的相对 CPU 份额；
- 只对经线程映射确认的核心回调 TID 尝试低优先级 `SCHED_FIFO`；
- 权限、策略或线程识别失败时回退到 `SCHED_OTHER`，并保留日志。

待通过 trace/回调插桩获得周期、执行时间与预算后，再评估是否增加可隔离的 `SCHED_DEADLINE` worker。

## 8 核拓扑假设

默认布局不是对物理“大核/小核”编号的断言，只是 8 个逻辑 CPU 上的初始部署假设：

| 组 | 默认 cpuset | 默认 `cpu.weight` | 预期任务 |
|---|---:|---:|---|
| `core` | `4-5` | `700` | AMCL、局部控制器与最小驱动桥接 |
| `essential` | `0-3,6-7` | `200` | planner、costmap 更新 |
| `opportunistic` | `0-3,6-7` | `100` | RViz、地图保存、日志导出 |

部署前必须运行 `lscpu -e` 确认拓扑，并用 `GO2_CORE_CPUS`、`GO2_ESSENTIAL_CPUS`、`GO2_OPPORTUNISTIC_CPUS` 覆盖默认值。脚本在非 8 核主机上会停止；经人工确认后可用 `GO2_ALLOW_NON8=1` 放宽检查。

`essential` 与 `opportunistic` 共享 `0-3,6-7`，因此两者的 `cpu.weight` 确实存在可竞争的公共 CPU，同时 `core` 的 `4-5` 不与它们重叠。`cpu.weight` 的范围是 `1..10000`，只在可共核任务同时就绪时生效。它不是硬配额，因此本骨架故意不写 `cpu.max`，以免多线程进程在硬限下触发线程创建补偿。RViz 等任务还应同时降低发布频率或关闭不需要的图层，形成“软权重 + 数据流节流”的双重约束。

## 离线验证

在任意带 Python 3.9+ 的环境，于工作空间根目录执行：

```bash
python3 -m unittest discover -s system_layer/tests -v
python3 -m py_compile \
  system_layer/preflight/preflight.py \
  system_layer/preflight/thread_map.py \
  system_layer/runtime/degrade_loop.py \
  system_layer/scheduler/priority_manager.py \
  system_layer/scheduler/degrade_controller.py \
  system_layer/monitor/latency_probe.py

bash -n system_layer/cgroup/setup_groups.sh
bash -n system_layer/cgroup/attach_pids.sh
bash system_layer/cgroup/setup_groups.sh --print-layout
bash system_layer/cgroup/setup_groups.sh --dry-run
python3 system_layer/scheduler/priority_manager.py \
  --target amcl=1234 --dry-run --json
```

以上命令不会修改调度策略或 cgroup；`setup_groups.sh` 默认就是 dry-run。`amcl=1234` 只验证策略表与 CLI，不代表 PID/TID 1234 是真实回调线程。

## Linux 真机启用顺序

以下命令必须在目标 Ubuntu 22.04 主机执行；先完成 `lscpu -e` 和权限核验。

### 1. 只读预检

先加载 ROS 2 Humble 环境并运行只读检查；任何 blocking failure 都应先修复，不要直接写 cgroup：

```bash
source /opt/ros/humble/setup.bash
sudo -E python3 system_layer/preflight/preflight.py \
  --output data/preflight/preflight.json
```

`--skip-ros` 只用于主机检查，结果中的 ROS 项会标为 skipped，不会标为 pass。`--allow-non8` 只能在人工确认 CPU 拓扑后，把非 8 核差异降为 warning。

### 2. 创建 cgroup 层级

```bash
chmod +x system_layer/cgroup/*.sh
sudo bash system_layer/cgroup/setup_groups.sh --apply
cat /sys/fs/cgroup/go2_aios/core/cpuset.cpus
cat /sys/fs/cgroup/go2_aios/core/cpu.weight
```

如拓扑编号不同：

```bash
sudo env \
  GO2_CORE_CPUS=4-5 \
  GO2_ESSENTIAL_CPUS=0-3,6-7 \
  GO2_OPPORTUNISTIC_CPUS=0-3,6-7 \
  bash system_layer/cgroup/setup_groups.sh --apply
```

### 3. 迁移进程

优先从 launch 日志取得实际 PID，再显式迁移：

```bash
sudo bash system_layer/cgroup/attach_pids.sh --group core --pid <AMCL_PID>
sudo bash system_layer/cgroup/attach_pids.sh --group core --pid <CONTROLLER_PID>
sudo bash system_layer/cgroup/attach_pids.sh --group essential --pid <PLANNER_PID>
sudo bash system_layer/cgroup/attach_pids.sh --group opportunistic --process-name rviz2
```

Linux 的 `/proc/PID/comm` 最多保留 15 个字符，且 ROS 2 graph node name 没有可移植的 PID 反查接口。命令行匹配可作为辅助，但必须先加 `--dry-run` 检查：

```bash
sudo bash system_layer/cgroup/attach_pids.sh \
  --group core \
  --commandline-contains /opt/ros/humble/lib/nav2_controller/controller_server \
  --dry-run
```

`cgroup.procs` 迁移的是整个进程，DDS 工作线程会随进程一起进入目标组。若要把某个回调线程单独放入 threaded cgroup，还需要对 ROS 2 executor 与线程命名做专项改造，本骨架不假装普通进程迁移已经实现线程级回调隔离。

迁移前后都应保存线程证据：

```bash
sudo python3 system_layer/preflight/thread_map.py \
  --pid <AMCL_PID> --pid <CONTROLLER_PID> --pid <PLANNER_PID> \
  --format json --output data/preflight/thread_map.json
```

该文件是判断线程是否漏绑的证据，不会自动断言哪个 TID 是 AMCL 或 controller 回调。

### 4. 应用调度策略

`amcl` 与 `controller_server` 在策略表中标记为需要显式线程解析，`--discover` 不会猜测它们的主线程。需要先用回调插桩或线程命名确认 TID，再把 `amcl_callback_thread`、`controller_callback_thread` 映射到 TID；当前共享策略在加载时将任务名规范化为进程名，因此实际操作应显式传入已核验的目标：

```bash
sudo python3 system_layer/scheduler/priority_manager.py \
  --target amcl=<VERIFIED_CALLBACK_TID> \
  --target controller_server=<VERIFIED_CALLBACK_TID> \
  --target planner_server=<PLANNER_PID> \
  --target rviz2=<RVIZ_PID> \
  --json
```

不要把 `--include-threads` 与实时策略一起使用；它会把匹配进程的所有线程作为目标，可能让 DDS 与 executor 线程同时进入实时策略。

### 5. 采集与降级

先录制一个窗口并生成 JSON：

```bash
python3 system_layer/monitor/latency_probe.py \
  --duration 60 \
  --output /tmp/amcl_probe.csv \
  --summary-json /tmp/amcl_probe.json

sudo python3 system_layer/scheduler/degrade_controller.py \
  --report /tmp/amcl_probe.json \
  --cgroup-root /sys/fs/cgroup \
  --state-file /run/go2_aios/degrade_state.json \
  --dry-run --json
```

移除 `--dry-run` 后才会写入权重。默认在 P95 大于 `250 ms` 时把 `go2_aios/opportunistic/cpu.weight` 按 `0.5` 缩小，连续 3 个窗口 P95 不超过 `180 ms` 时恢复原值。上述阈值是待标定初值，不是已验证结论。

连续多窗口建议使用编排器。先执行 dry-run，确认事件与报告链路，再取消 `--dry-run`：

```bash
sudo python3 system_layer/runtime/degrade_loop.py \
  --windows 3 --window-seconds 60 \
  --report-dir data/degrade_loop \
  --events-csv data/degrade_loop/degrade_events.csv \
  --cgroup-root /sys/fs/cgroup \
  --state-file /run/go2_aios/degrade_state.json \
  --dry-run
```

编排器逐窗追加 `loop_id`、P95、样本数、动作前后权重、错误与日志路径；默认遇错停止，可用 `--on-error continue` 保留后续窗口。`--dry-run` 会真实采集探测窗口，但控制器不写 cgroup 或状态文件，事件中会标记 `dry_run=true`。

## 已知限制与提交前动作

1. `latency_probe.py` 直接测得的是相邻消息到达间隔和消息 header age，不是 AMCL 回调内部执行时间；要测真正的 callback turn-around time，必须在 AMCL 输入/输出处插桩，或引入 ROS 2 tracing。
2. ROS 2 默认 executor 的线程归属尚未验证；未完成线程命名与映射前，不应声称已对“AMCL 回调”设置 `SCHED_FIFO`。
3. 当前没有 AI 模型推理任务，因此未实现“轻量化推理引擎”考核项；若决定补齐，应接入真实模型并单独给出精度、内存、端到端推理时延证据，不能用 AMCL 粒子数代替 AI 推理。
4. 最小安全实验先做 `Baseline vs Isolation_only`；只有线程映射验证完成后再启用 `SCHED_FIFO` 组，避免把失败实验归因于完整方案。
5. 实验结束或部署环境变化时，应确认 `cpu.weight` 已恢复，且 `cat /sys/fs/cgroup/go2_aios/*/cgroup.procs` 中的 PID 归属符合预期。
6. `.github/workflows/ci.yml` 只运行离线检查，不执行 sudo、cgroup 写入、ROS 2 或 Go2 真机测试。
