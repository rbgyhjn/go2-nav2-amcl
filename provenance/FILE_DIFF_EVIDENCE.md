# 文件级增量证据

核验日期：2026-12-16（Asia/Shanghai）

## 核验对象

- 项目：`rbgyhjn/go2-nav2-amcl`，HEAD `8a022d5ca389af2a9b793849e28956992f6a52a5`
- 上游：`FishPlusDragon/unitree-go2-slam-toolbox`，HEAD `31d7eee2cd763c700faae41c730ba174e53bb033`

## 可复核结论

| 项目 | 结果 | 对申报口径的影响 |
|---|---:|---|
| 审计基线提交总数 | 1 | 审计时未达到初赛不少于 8 次的要求 |
| 上游提交总数 | 14 | 上游历史完整，但当前项目未保留该提交链 |
| 当前项目跟踪文件总数 | 182 | 包含大量上游资产与内嵌第三方库 |
| `src/` 下同名且逐字节一致的文件 | 173 | 不得归为本队新增 |
| `src/` 下发生变化的同名文件 | 3 | 仅 launch、参数和地图安装配置 |
| 新建的 `go2_navigation2/maps/` 文件 | 3 | 示例地图与说明，不是系统调度机制 |
| 调度/资源管理关键词命中 | 0 | 当前公开基线未实现 proj4 系统层能力 |
| 根目录许可证文件 | 未发现 | 需先确认并补齐，不能自行假设许可 |

2026-12-16 将审计基线 fork 到 `Chilli-qwe/go2-nav2-amcl` 后，已按来源、cgroup、调度/探针、实验、设计文档、方案源文件、导出材料和仓库入口拆成 8 个新提交。当前 fork 总提交数至少为 9，已满足“初赛不少于 8 次”的数量门槛；后续修订提交继续增加，但数量满足不等于真机验证或实验证据完整。

## 当前项目中的 3 个修改文件

1. `src/go2_navigation2/CMakeLists.txt`
   - 将 `maps` 目录纳入安装。
2. `src/go2_navigation2/config/nav2_params.yaml`
   - 控制器频率从 10 Hz 调为 15 Hz；
   - 合成线速度上限从 0.26 调为 0.55；
   - 加减速上限与平滑频率调整；
   - `velocity_smoother.feedback` 从 `CLOSED_LOOP` 改为 `OPEN_LOOP`。
3. `src/go2_navigation2/launch/go2_nav2.launch.py`
   - 增加 `map` 参数并默认加载 `my_room.yaml`；
   - 补齐已有可执行节点的启动；
   - 为 `driver` 传入 `driver.yaml`。

## 需要纠正的旧文档表述

原仓库 `docs/功能实现与测试记录.md` 将 `src/go2_driver/src/driver.cpp` 列为“相对早期上游的工程修改”。与上游最终提交比较后，该文件逐字节一致；上游提交 `9801be5` 已包含相应里程计/TF 改动。因此必须将该文件改列为上游来源，不能继续计入本队增量。

## 证据生成方式

在具备 Git 和 PowerShell 7 的环境中，可将两个仓库克隆到不同目录后执行以下只读核验：

```powershell
git -C <project> rev-list --count HEAD
git -C <upstream> rev-list --count HEAD
git -C <project> log -1 --format="%H %aI %s"
git -C <upstream> log -1 --format="%H %aI %s"
```

本材料没有改写任何既有上游文件，也没有把本次新增的提交包归入上述历史提交。
