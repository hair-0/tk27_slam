# 迁移记录

当前迁移目标为 `tk27_slam`，旧 `tk26_navigation` 提供来源和参数基线。SLAM 源码、启动接线和地图界面已迁入。
开发机与目标机的后续顺序见 [迁移计划](TODO.md)，构建和运行证据见 [验收记录](VALIDATION.md)。

参考源码提交：f82e397b0fb7ea2e3b179b95e9488fb0f452d04b。
这条提交是读取时的仓库 HEAD。实际采用的参数和行为树文件的校验值随来源记录保留。 [文件校验值](reference_checksums.json)

| 旧包能力 | 新位置 / 处理 |
| --- | --- |
| bringup_launch / bringup_dwb / full_dwb 等重复入口 | navigation.launch.py，mode/controller 参数 |
| navigation_launch / navigation_dwb 的复制节点图 | bringup.py 中一个显式 Nav2 节点表 |
| AMCL + map_server | mode=mapped，独立 localization.yaml |
| EKF / no_ekf 变体 | odometry=ekf/external，独立 ekf.yaml |
| SLAM 导航 | mode=slam 与 slam.launch.py，算法通过外部 launch 接入 |
| rolling costmap 思路 | mode=mapless，完整 odom 坐标系配置 |
| MPPI / DWB 大 YAML | 公共配置 + 控制器小文件 |
| Tracking / TrackingCruise | 共用 features/tracking.yaml，所有模式一致 |
| 8 个公开行为树 | 保留旧文件名及控制器 ID |
| STVL 模式 | 可选 layers/stvl.yaml；未安装时提前失败 |
| driver gate / nav ready / crash shutdown | 独立 readiness 节点 + launch 事件处理 |
| RViz 多入口 | 建图用独立 `slam_bringup rviz.launch.py`，导航保留 `rviz` 和 `rviz_config` 参数 |
| 硬件 driver / lidar odom 入口 | `slam_bringup` 提供独立 MID360 与里程计入口，复用现有硬件驱动 |
| FAST-LIO / KISS-ICP | 两个独立后端包，共用基座适配、车体裁剪和建图。标准入口以 `backend` 选择 |
| 历史地图 | 用外部 `map` 参数加载，地图及其图像按同一相对目录部署 |
| 地图保存和重启续建 | 通过 Map Server 保存栅格，SLAM Toolbox 序列化位姿图，`slam_bringup` 接收归档前缀与起始位姿 |
| 跟随视觉、follow_server、任务行为树 | 保持独立包，不耦合到导航基础设施 |
| Map Studio 地图制作和定位 | 已迁入 `src/map_studio`，接入新建图、保存、续建 API 和 Nav2 定位 |
| 调试脚本、nav_monitor 等 | 保留在原工程 |

没有保留旧 composed container 分支。新入口统一使用独立进程，省去
自定义 std::_Exit 容器与双份启动图。代价是额外进程/通信开销，需在目标机器人
实测 CPU 后决定是否值得再加入组合式启动。

控制器参数以旧 DWB 文件和旧 MPPI 的 FollowPath 为基线；跟随统一选用
DWB 文件中的 Tracking/TrackingCruise，消除跨配置漂移（旧 MPPI 跟随项甚至
保留了非零横向采样，而运动模型为 DiffDrive）。没有声称新的统一参数已完成实车调优。

修复或明确化：
- 使用共享机器人配置的实际 footprint。
- 默认所有 use_sim_time 一致，避免旧 YAML 默认仿真时间影响实车。
- 所有速度出口经过 smoother，包含 behavior_server 恢复动作。
- 解析时检查 MPPI 周期，检查行为树控制器和 goal checker 引用。
- 无图不订阅 static map；Humble RemovePassedGoals 由 launch 绑定坐标系。
  该节点的端口默认值可参照
  [Nav2 Humble 源码](https://github.com/ros-navigation/navigation2/blob/humble/nav2_behavior_tree/plugins/action/remove_passed_goals_action.cpp)。
- EKF 删除不被 robot_localization 识别的 kissicp/kissicp_config 键；
  原键没有形成有效输入，本次没有擅自接入额外雷达里程计。
- 输入等待使用单调墙钟；暂停 /clock 仍能超时并退出。

## 当前验证边界

导航基线曾在 tksrv 使用合成输入运行。Ubuntu 22.04 / Humble 开发环境已在标准工作区根目录构建七个包，
并验证两套后端合成建图、栅格图保存重载、
位姿图续建及 Map Studio 网页打包。目标机待验证实时 MID360 的延迟和丢包、SLAM 接入 Nav2 及车上低速动作。
实机运行使用实时数据，可选录包用于开发机复测。狭窄通道、动态行人和跟随上层的闭环保留为对应功能的验收项。
[标准构建](../README.md#构建) · [实机验收步骤](VALIDATION.md#实机保存与导航)

## 算法来源资料

- [FAST-LIO 首次迁移](FAST_LIO_MIGRATION.md)和[当前接口及构建](FAST_LIO_CLEANUP.md)。
- [KISS-ICP 迁移和构建](KISS_ICP_MIGRATION.md)。
- 随包保留的原始算法说明及校验值可用于比对来源。[ikd-Tree 说明](../src/fast_lio/include/ikd-Tree/README.md) · [KISS-ICP C++ 库说明](../src/kiss_icp/cpp/kiss_icp/README.md)

