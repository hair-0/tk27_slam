# 迁移进度与验收计划

SLAM 主链路和 Nav2 基础接线已从 `tk26_navigation` 迁入 `tk27_slam`。开发机已通过构建、合成建图、地图保存重载和位姿图续建，下一阶段在机器人主控上复现构建并联调实时数据。主控环境为 Ubuntu 22.04、ROS 2 Humble，连接 MID360 与底盘。
[命令手册](../README.md) · [项目结构](structure.md) · [验收记录](VALIDATION.md)

## 迁移进度

| 环节 | 已完成和验证情况 | 剩余验收 |
| --- | --- | --- |
| 源码与构建 | 七个 ROS 包和独立 Livox 驱动已在 Ubuntu 22.04 / Humble 开发环境构建，已核对安装后的包、SDK2 动态库和参数文件来源 | 主控从源码重建并复核运行时路径 |
| 现场命令 | `./tk` 提供启动、状态、保存、录包和 Map Studio 短命令。替身测试覆盖 12 条命令路径，同进程 ROS 测试验证了状态与位姿图服务接线 | 在主控验证进程间 DDS 发现、实时存图和录包 |
| MID360 与整车配置 | 默认入口读取项目内的 `config/robot.yaml`。MID360、SLAM、RViz2、里程计、scan 与 Nav2 可分别启动。先前的合成测试覆盖 MID360 JSON 相对路径、RViz2 预设和公共时钟参数 | 准备实车 JSON 和安装外参，检查实际时钟、延迟和丢帧 |
| FAST-LIO2 与 KISS-ICP | 两套后端共用里程计基座适配、车体裁剪、LaserScan 和 SLAM Toolbox。27 秒合成输入中，FAST-LIO2 输出 265 帧里程计和 scan，KISS-ICP 输出 269 帧，各生成 5 张不同的栅格图，发布者与同时间戳 TF 检查通过 | 以实时输入核对初始化、直行、转向和低速闭环，检查地图边界、朝向、尺度与运行稳定性 |
| RViz2 | 地图、LaserScan 和 TF 视图预设及独立启动入口已迁入。已验证话题配置、晚加入收图和进程退出 | 在实际图形会话检查地图、scan 和 TF 叠合。这是实车建图的基础验收 |
| 保存地图与重启续建 | Map Saver 和 Map Server 已验证栅格图保存与重载。合成位姿图已验证恢复、扩图、另存及破损归档拒绝 | 保存实车图，验证 AMCL 定位，按已知起始位姿重启并对齐旧图、扩图另存 |
| Nav2 | 三种导航模式和 DWB、MPPI 已用合成导航输入验证。共用配置入口已验证缺输入超时退出，控制节点保持未启动 | 让 Nav2 消费实时 SLAM 的地图、扫描、里程计和 TF，验证规划、低速到达及停车 |
| Map Studio | 地图浏览编辑、建图控制、保存、续建和定位接口已迁入。默认读取同一份整车配置，地图放在 `data/maps/`。前端生产构建与 ROS I/O 测试已有验收记录 | 补齐 Python Web 依赖，验证 HTTP 和浏览器端到端流程 |

- 2026-10-13，tksrv 在隔离 ROS 域以合成地图、scan、里程计和 TF 运行 Nav2，覆盖生命周期激活、规划、单点和多点目标、进程退出及故障场景。在线建图模式的输入由测试脚本提供。[导航基线](VALIDATION.md#2026-10-13-结果)
- 2026-11-19 至 2026-11-20，开发机通过双后端建图、栅格重载、位姿图续建和整车 YAML 复验。该轮有 298 项 Python/ROS 测试、4 项 CTest 和 66 项前端测试通过。[共用启动配置复验](VALIDATION.md#共用启动配置复验) · [上车前开发机复验](VALIDATION.md#上车前开发机复验) · [Map Studio 源码验证](VALIDATION.md#map-studio-源码验证)
- 2026-11-25，整车配置和运行数据收归项目目录，日常启动默认加载项目配置。七包重建和短命令加载均通过，317 项 Python/ROS 测试和 4 项 CTest 通过。[项目内配置与短命令复验](VALIDATION.md#项目内配置与短命令复验)
- 2026-12-01，验证了 `./tk` 的命令分发、ROS 图观察和归档。三项归档测试通过，另用 Nav2 Map IO 验证了栅格图保存重载。[现场命令复验](VALIDATION.md#现场命令复验)

## 旧版功能对照

参考源码提交为 `f82e397b0fb7ea2e3b179b95e9488fb0f452d04b`，对应读取旧仓库时的 HEAD。采用的参数和行为树文件保留了来源校验值。[文件校验值](reference_checksums.json)

| 旧版功能 | 迁移后的位置或处理 |
| --- | --- |
| `bringup_launch`、`bringup_dwb`、`full_dwb` 等重复入口 | `navigation.launch.py` 统一提供 `mode` 和 `controller`，由 `bringup.py` 维护一份显式 Nav2 节点表 |
| AMCL 与 Map Server | `mode:=mapped` 使用独立 `localization.yaml`。历史地图从外部路径加载，部署时保留地图 YAML 中引用图像的相对路径 |
| EKF 与 `no_ekf` 变体 | `odometry:=ekf` 或 `odometry:=external`，EKF 参数位于独立 `ekf.yaml` |
| SLAM 导航 | `mode:=slam` 消费 SLAM 输出，`navigation_bringup` 的 `slam.launch.py` 支持挂接外部 SLAM launch |
| Rolling costmap | `mode:=mapless` 使用 odom 坐标系的滚动代价地图 |
| MPPI、DWB 大份 YAML | `navigation_config` 提供公共参数、控制器、模式和功能覆盖文件 |
| Tracking、TrackingCruise 和 8 个公开行为树 | 共用 `features/tracking.yaml`，保留行为树文件名及控制器 ID |
| STVL 模式 | 通过 `layers/stvl.yaml` 启用，缺插件时在启动前报错 |
| 驱动门控、导航就绪、节点崩溃处理 | 独立就绪检查节点和 launch 事件处理 |
| 雷达驱动与里程计综合入口 | `slam_bringup` 提供独立 MID360、里程计、scan、建图入口，复用现有硬件驱动 |
| FAST-LIO2 与 KISS-ICP | 独立算法包，通过统一入口的 `backend` 选择，复用基座适配、裁剪和二维建图 |
| RViz 多入口 | 建图使用 `slam_bringup` 的 `rviz.launch.py`，导航保留 `rviz` 和 `rviz_config` 参数 |
| 保存地图与重启续建 | Nav2 Map Saver 保存栅格，SLAM Toolbox 保存位姿图，`slam_bringup` 接受位姿图归档前缀与起始位姿 |
| Map Studio | `src/map_studio` 接入建图、保存、续建及 Nav2 定位 |
| 跟随视觉、`follow_server`、任务行为树和 `nav_monitor` 等调试工具 | 由原工程或上层独立包维护。底盘与相机驱动也独立部署 |

FAST-LIO2、KISS-ICP、SLAM 编排和 Nav2 的具体修正集中记录在 [清理记录](cleanup.md)。

## 上车前与实车验收计划

### 1. 主控重建与配置

- [ ] 在主控准备源码、ROS 2 Humble、完整 Nav2 和独立 Livox 驱动，从 `tk27_slam` 根目录构建。核对 `livox_ros_driver2`、`fast_lio`、`kiss_icp`、`slam_bringup` 与 Nav2 包的安装来源。
- [ ] 准备 `config/local/MID360_config.json` 和实际安装外参。检查 `config/robot.yaml` 的实时时钟、后端和机器人配置。记录源码版本、现场参数和启动日志。

完成条件为主控可从源码复现部署，运行时加载预期的包与该车配置。[构建命令](setup.md#构建工作区) · [整车启动命令](../README.md#by-hand) · [包来源检查](setup.md#加载运行环境)

### 2. 实时建图与 RViz2

- [ ] 分别运行 `./tk base`、`./tk lidar`、`./tk slam`。先用默认 FAST-LIO2 静止初始化，再执行直行、原地转向和低速闭环。检查实际外参、速度方向、车体裁剪与近处障碍保留。
- [ ] 在主控图形会话或连到同一 ROS 图的终端打开 RViz2，检查地图边界、朝向、尺度和 scan 叠合。核对 `odom → base_link`、`map → odom` 及 `/scan` 的发布者，重新打开查看器确认可收到地图。联调前可用房间样本检查图形链路。
- [ ] 停止当前 SLAM 后切换到 KISS-ICP，在相同安装和扫描配置下复验备选链路。记录输出停更、延迟、丢帧、配准退化及资源占用。

完成条件为实时 SLAM 输出稳定，scan 与里程计的时间戳能查询到对应 TF，地图上可辨认实际环境，RViz2 能持续显示并在晚加入时收图。[实机步骤](VALIDATION.md#实机保存与导航) · [RViz2 回放样本](VALIDATION.md#开发机回放样本)

### 3. Nav2 联动、保存与续建

- [ ] 在线建图稳定后，设 `nav2.mode: slam`，运行 `./tk nav`。核对输入就绪、生命周期节点激活、规划成功、低速短目标到达与停车。
- [ ] 在 RViz2 检查地图，在建图主机用 `./tk save` 保存同一前缀的 `.yaml`、`.pgm`、`.posegraph`、`.data`。停止组合 SLAM，改用独立里程计和 scan。Nav2 切换到 `mapped` 并加载保存图，从 RViz2 设置 AMCL 初始位姿并检查扫描对齐。
- [ ] 从已知起始位姿恢复位姿图，检查旧图对齐，再进入新区域扩图并另存。保留实机报告、地图归档、资源占用和遇到的问题。
- [ ] 根据部署需要，用支持命名空间的独立入口验收话题和 TF。狭窄通道、动态行人及跟随上层分别按对应功能要求验收。

完成条件为板端实时建图支持低速导航，保存的栅格图支持 AMCL 定位，恢复的位姿图可对齐旧区域并扩图另存。[实机保存与导航](VALIDATION.md#实机保存与导航) · [位姿图续建](VALIDATION.md#位姿图续建)

### 4. 按需录包和回放

实车直接使用实时传感器数据。需要在开发机复现故障、比较后端或调整参数时，可额外录制 MID360 原始点云和 IMU。

- [ ] 用 `./tk record` 录制到 `data/bags/`，再用 `ros2 bag info` 核对 `/livox/lidar` 和 `/livox/imu`。检查点云字段、雷达 frame、逐点时间单位以及点云和 IMU 的时间基准。
- [ ] 对比后端时使用同一录包、回放速率、几何配置和建图参数。保留接口报告及 RViz2 画面，记录首图耗时、延迟 P95、停更、闭环轨迹、地图边界和资源占用。

[录包步骤](VALIDATION.md#构建与录包) · [双后端回放](VALIDATION.md#两套后端回放)

### 5. Map Studio 联调

- [ ] 安装 Python Web 依赖并补跑 HTTP 测试。在浏览器验证地图浏览与编辑、建图启动与保存、设置起始位姿与续建、控制会话释放及失败后的重启。
- [ ] 使用 tinker-sim 联调时，检查 `/clock` 与基座输入。按需对照 RViz2 的地图与位姿显示。

[Map Studio 验收顺序](../src/map_studio/README.md#验收顺序)

## 算法来源

- FAST-LIO2 的原始迁入范围、校验值与后续清理分别记录在算法文档中。[首次迁移](FAST_LIO_MIGRATION.md) · [当前接口与清理](cleanup.md#fast-lio2) · [ikd-Tree 原始说明](../src/fast_lio/include/ikd-Tree/README.md)
- KISS-ICP 的 ROS wrapper、C++ core 来源及构建改动记录在算法文档中。[迁移和构建](KISS_ICP_MIGRATION.md) · [C++ 库原始说明](../src/kiss_icp/cpp/kiss_icp/README.md)
