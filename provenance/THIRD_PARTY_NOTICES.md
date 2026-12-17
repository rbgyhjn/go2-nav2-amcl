# 非本队来源与许可状态说明

本文件用于在正式提交前如实披露来源。它不是对尚未确认许可的上游代码授予许可证，也不能替代权利人提供的正式授权文本。

## 已核验的基线关系

| 来源 | 本作品中的角色 | 核验结果 |
|---|---|---|
| [rbgyhjn/go2-nav2-amcl](https://github.com/rbgyhjn/go2-nav2-amcl) 提交 `8a022d5ca389af2a9b793849e28956992f6a52a5` | 审计基线 | 审计时仅有 1 次初始提交，未包含候选 `system_layer/` |
| [Chilli-qwe/go2-nav2-amcl](https://github.com/Chilli-qwe/go2-nav2-amcl) | 本次 fork 与后续提交目标 | 在本 fork 上新增系统层、实验工具、来源证据和赛事材料；真机验证仍未完成 |
| [FishPlusDragon/unitree-go2-slam-toolbox](https://github.com/FishPlusDragon/unitree-go2-slam-toolbox) 提交 `31d7eee2cd763c700faae41c730ba174e53bb033` | 当前项目的上游来源 | 上游已有 Go2 驱动、SLAM、感知、模型、EKF 及 `go2_navigation2` 包骨架、launch 和参数基线 |
| ROS 2 Humble、Nav2、slam_toolbox、robot_localization | 导航、定位、规划、控制与生命周期基础能力 | 第三方开源软件，不应计作本队实现 |
| Ubuntu 22.04、Linux cgroup v2、Cyclone DDS、unitree_ros2 | 操作系统、资源管理接口、通信与设备协议基础 | 第三方基础系统；本队只新增上层的分组、监测与降级逻辑 |

当前项目相对上述上游最终提交的文件级差异经 SHA-256 复核为：

- 173 个同名源码文件逐字节一致；
- 3 个同名文件有改动：`src/go2_navigation2/CMakeLists.txt`、`src/go2_navigation2/config/nav2_params.yaml`、`src/go2_navigation2/launch/go2_nav2.launch.py`；
- 新增 `src/go2_navigation2/maps/my_room.yaml`、`my_room.pgm`、`README.md`，以及 `.gitignore`、`docs/功能实现与测试记录.md`，并改写了根 `README.md`；
- `src/go2_navigation2/src/navigation.cpp` 仍是输出 `hello world go2_navigation2 package` 的占位程序；
- `src/go2_driver/src/driver.cpp` 与上游最终提交一致，不能列为当前队伍修改。

因此，在审计基线中，可由文件差异直接证明的增量是 launch 接入补全、导航参数、示例地图和文档。它们属于应用集成与调优证据，不构成 proj4 所要求的操作系统资源管理机制。本 fork 后续提交中的 `system_layer/` 与实验工具是本次新增的候选实现，尚未完成 Go2 EDU 真机验证，不得在最终材料中表述为既有成果或已验证收益。

## 已存在的第三方版权声明

以下声明已在原文件中存在，二次分发时必须保留，不能删除或改写：

- `src/base/go2_core/include/nlohmann/**` 与 `src/base/go2_twist_bridge/include/nlohmann/**` 中的 nlohmann/json：文件头标注 `SPDX-FileCopyrightText: 2013-2022 Niels Lohmann` 与 `SPDX-License-Identifier: MIT`。
- `src/go2_perception/**` 中源自 `pointcloud_to_laserscan` 的文件：保留 Willow Garage, Inc.（2010-2012）和 Eurotec, Netherlands（2019）的 BSD 风格版权与许可文本。

## 尚未解决的许可项

- 当前仓库和 FishPlusDragon 上游仓库均未发现根目录 `LICENSE`、`COPYING` 或 `NOTICE`。
- 当前仓库 7 个 ROS 包的 `package.xml` 仍将 `<license>` 写为 `TODO: License declaration`。
- `go2_description` 模型及若干上游 Go2 源码未见明确的逐文件许可声明。
- 在权利人书面确认前，不应自行添加一个与上游意图无关的根许可证，也不应对外宣称整个仓库已有清晰、统一的开源许可。

正式提交前，队伍应至少完成：

1. 联系 FishPlusDragon 上游作者确认代码、URDF/DAE 模型及示例资源的许可与二次分发条件；
2. 根据确认结果补齐根许可证及 `package.xml`，同时保留所有第三方文件头；
3. 将本文件更名为或补充到 `NOTICE.md`、根 `README.md` 的“来源与许可”章节；
4. 将最终结论同步到技术方案书、PPT 和答辩问答。
