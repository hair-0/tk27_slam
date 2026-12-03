# 项目结构与构建说明

`tk27_slam` 是面向 Ubuntu 22.04 / ROS 2 Humble 的建图与导航工作区。实车主控运行独立的 MID360、底盘和相机驱动。本项目接收驱动输出，提供雷达里程计、二维建图、地图查看与归档，以及 Nav2 定位和导航。部署和运行命令见 [README](../README.md)，功能迁移与后续验收计划见 [Migration.md](Migration.md)。

## 目录与模块

```text
tk27_slam/
├── README.md                         功能与命令
├── tk                                现场启动、观察、保存与录包入口
├── config/
│   ├── robot.yaml                     随仓库提供的整车启动配置
│   └── local/                         实车 JSON 与校准文件
├── data/
│   ├── maps/                          栅格图、位姿图和命名位姿
│   └── bags/                          录包和复验样本
├── src/
│   ├── fast_lio/                      FAST-LIO2 算法、IKFoM、ikd-Tree
│   ├── kiss_icp/                      KISS-ICP ROS 节点与 C++ 算法
│   ├── odometry_adapter/              传感器里程计到基座的转换
│   ├── slam_bringup/                  雷达、里程计、scan、建图与 RViz2
│   │   ├── launch/
│   │   ├── config/
│   │   ├── rviz/
│   │   └── src/                       车体裁剪与续建扫描门控
│   ├── navigation_bringup/            Nav2 与整车启动编排
│   │   ├── launch/
│   │   ├── navigation_bringup/         参数合成、节点编排与就绪检查
│   │   └── behavior_trees/
│   ├── navigation_config/             Nav2 参数与机器人配置
│   │   └── config/
│   └── map_studio/                    地图和命名位姿的浏览器工具
│       ├── map_studio/                 Python 服务、ROS I/O 与进程管理
│       └── web/                        React、TypeScript 与 Vite
├── tools/                             SLAM 检查与隔离导航测试
└── docs/                              结构、迁移计划、验证与源码来源
```

| ROS 包 | 主要职责 |
| --- | --- |
| `fast_lio` | 运行 `fastlio_mapping`，将 MID360 点云和 IMU 融合成传感器里程计及去畸变点云。 |
| `kiss_icp` | 运行 `kiss_icp_node`，从点云配准得到雷达里程计、去畸变点云。算法 core 随包构建，使用系统 Eigen、Sophus、TBB 和 robin-map。 |
| `odometry_adapter` | 将传感器里程计的位姿、速度和 6×6 协方差转换到基座，保留原时间戳，从同一组标定参数发布动态和静态 TF。 |
| `slam_bringup` | 选择并接线里程计后端，以基座坐标裁掉车体点并转换 LaserScan，调用 SLAM Toolbox。另有独立 MID360 与 RViz2 入口。 |
| `navigation_bringup` | 提供整车配置入口、通用 Nav2 节点图、参数合成、输入检查、生命周期检查和行为树。 |
| `navigation_config` | 安装 Nav2 基础参数、模式覆盖、控制器、定位和 EKF 参数，以及车型和整车启动示例。 |
| `map_studio` | 提供地图浏览、编辑和命名位姿管理，按需通过 ROS 服务和 launch 执行建图、保存、续建及有图定位。 |

算法、基座适配、SLAM 和导航包各有本地回归测试。Map Studio 的 Python 测试与前端测试分别位于 `test/` 和 `web/`。 `tools/check_slam.py` 检查实际运行图上的消息、时间戳和 TF，`tools/smoke_navigation.py` 与 `tools/check_failures.py` 用于隔离 ROS 域中的导航和异常路径检查。[测试与验收](VALIDATION.md)

## 构建顺序与部署目录

```text
Ubuntu 22.04 / ROS 2 Humble
    └── 独立 Livox 工作区 livox_ws
            ├── Livox SDK2
            └── livox_ros_driver2
                    └── tk27_slam
                            ├── C++ 节点、Python 包及配置
                            └── Map Studio 的静态网页（按需）
```

1. **系统层。** 使用 Humble 的 ROS 2 工具链和消息接口。C++ 构建使用 CMake、colcon、PCL 和 Eigen，KISS-ICP 还需要 Sophus、TBB 和 robin-map。运行时按功能准备 SLAM Toolbox、pointcloud_to_laserscan、RViz2、Nav2 和 robot_localization。[系统依赖](setup.md#ubuntu-2204-系统依赖)
2. **驱动层。** 使用本机的 Humble 版 Livox 安装前缀。首次构建时把 SDK2 和 `livox_ros_driver2` 装入同一个独立前缀。SDK2 提供硬件通信库，驱动提供 MID360 节点及 `CustomMsg` 构建接口。FAST-LIO2 在编译时需要这个接口，即使标准 MID360 配置运行时使用的是 PointCloud2。[Livox 工作区构建](setup.md#独立-livox-工作区)
3. **可选网页打包。** 需要 Map Studio 时，先在 `src/map_studio/web` 按锁定依赖生成 `web/dist`，再执行 colcon。安装过程把静态文件复制到包的 share 目录。[Map Studio 安装](setup.md#map-studio)
4. **项目层。** 在新终端依次加载系统 Humble、Livox 安装环境，从 `tk27_slam` 根目录构建 `src/` 下的七个包。在 Ament 索引中检查 `livox_ros_driver2` 来自独立前缀，算法和启动包来自本机的 `tk27_slam/install`。本机的 `install/setup.bash` 加载运行环境并自动设置 `TK27_SLAM_ROOT` 指向本次构建对应的源码根目录。Map Studio 优先使用项目内的 `.venv/map-studio`。[构建 CLI](setup.md#构建工作区)

开发机和主控各自从源码生成 `build/`、`install/`、`log/`，部署时传输源码和必要的实车配置与地图。工作区可放在本机任意可写目录，`livox_ws/install` 可以是相邻目录，也可以使用主控已有的安装前缀。FAST-LIO2 和 KISS-ICP 在 CPU 上运行，RViz2 使用本地桌面或同一 ROS 图上图形终端的 OpenGL。

| 文件或数据 | 存放位置 |
| --- | --- |
| 共享默认 launch、参数、行为树、RViz2 预设 | 源码随各包维护，构建后从 Ament 索引定位包的 share 目录。 |
| 单车启动参数与硬件 JSON | 编辑项目根目录的 `config/robot.yaml`。MID360 默认读取 `config/local/MID360_config.json`，实测外参与其他本地参数可放在 `config/local/` 并用相对路径引用。 |
| 回放和续建配置 | 按需复制为 `config/replay.yaml` 或 `config/resume.yaml`，通过 `config_file` 选择。 |
| 地图与录包 | 栅格图、位姿图与命名位姿放在 `data/maps/`，录包归于 `data/bags/`。Map Studio 可用 `MAP_STUDIO_MAPS_DIR` 或 `--maps-dir` 自定义地图目录。 |
| 本机构建产物和验证日志 | 放在本工作区的 `build/`、`install/` 和 `log/`。ROS 日志默认写入 `log/ros/`。 |

`config/local/`、回放和续建配置副本、`data/`、`.venv/` 以及构建和日志目录由 Git 忽略。部署时把同车的硬件文件、必要地图与运行配置一并带到主控。

## 启动与运行关系

日常实车运行使用 `navigation_bringup` 的 `robot_*.launch.py` 入口。每个入口只启动一个组件，可在前台单独关闭和重启。`./tk` 保留为快捷命令，自动加载本机安装环境，并通过兼容入口 `profile.launch.py component:=...` 启动同一组件。[现场命令](../README.md#by-hand)

原生和快捷入口共用整车配置解析与分发，默认读取 `TK27_SLAM_ROOT` 下的 `config/robot.yaml`。启动日志显示实际使用的配置路径和组件，适用时同时显示里程计后端或 Nav2 模式。单车入口使用根命名空间。从项目根目录回放时，通过 `config_file:=config/replay.yaml` 选择单独配置，SLAM 与 RViz2 共用 `use_sim_time: true`，由 rosbag 提供点云、IMU 和 `/clock`。YAML 中的相对文件路径以所选配置所在目录为基准。[整车配置](../config/robot.yaml)

| 入口 | 负责启动 | 主要配置 |
| --- | --- | --- |
| `robot_lidar.launch.py` | 独立 Livox 驱动节点，按 10 Hz 发布雷达点云，点云 frame ID 为 `livox360`，同时发布 IMU。 | `mid360.config_path`。使用实时时钟。 |
| `robot_slam.launch.py` | 所选算法、基座适配器、车体裁剪、LaserScan 转换与 SLAM Toolbox。 | `slam.backend`、可选参数文件、续建位姿图与起点。 |
| `robot_rviz.launch.py` | 独立 RViz2 进程，显示栅格、LaserScan 和 TF。 | `rviz.rviz_config`、map frame 与话题。 |
| `robot_odom.launch.py` | 所选算法和基座适配器。 | 共用 `slam.backend`、安装外参和算法参数。 |
| `robot_scan.launch.py` | 车体裁剪和 LaserScan 转换。 | 共用 `slam.backend`、安装外参和扫描参数。 |
| `robot_nav.launch.py` | 用外部基座里程计启动选定的 Nav2 模式。 | `nav2.mode`、有图模式的 `nav2.map`、控制器、车型文件、参数覆盖和输入超时。默认车型为 `tinker_slam.yaml`。 |

底盘先独立启动。建图时依次启动 MID360、SLAM 和 RViz2，确认地图、scan 与 TF 正常后再接入在线 Nav2。有图和无图导航使用 `odometry` 与 `scan` 两个组件作为输入层。切换到有图定位前结束组合 SLAM，让 AMCL 接管 `map → odom`。已有扫描和基座 TF 时可单独使用 `mapping.launch.py` 启动 SLAM Toolbox。[SLAM 接口与独立入口](../src/slam_bringup/README.md)

### SLAM 数据与坐标系

```text
MID360 /livox/lidar（FAST-LIO2 另用 /livox/imu）
    └── FAST-LIO2 或 KISS-ICP
            ├── 原生传感器里程计 → 基座适配 → /odometry 和 odom → base_link
            └── 去畸变点云 → 按点云时间查 TF 并裁剪 → /scan
                                                            │
                                     /scan 与 TF → SLAM Toolbox
                                                            └── /map 和 map → odom
```

FAST-LIO2 的原生里程计以 IMU 为 child frame，KISS-ICP 以雷达为 child frame。车体裁剪按点云的时间戳查 TF，再在 `base_link` 中删除 `robot_mount.yaml` 内车体盒覆盖的点。转换器按 `scan.yaml` 的高度、角度和量程取点。标准配置下，scan 与该帧里程计保留同一时间基准。原始点云须保留逐点时间与正确的 frame，算法 YAML 负责声明时间单位及绝对或相对时间。[安装配置与 scan](../src/slam_bringup/README.md#安装配置与-tf)

| TF | 标准 SLAM 发布者 |
| --- | --- |
| `odom → base_link` | `odometry_adapter`。标准后端关闭自身动态 TF。 |
| `base_link → livox360` | `odometry_adapter`，使用 `robot_mount.yaml` 中的安装参数。 |
| `base_link → lidar_odom_base` | FAST-LIO2 模式下由 `odometry_adapter` 加发，结合算法 YAML 中固定的雷达至 IMU 外参。 |
| `map → odom` | 在线建图由 SLAM Toolbox 发布，保存图定位由 AMCL 发布。 |

切换后端或回放时间倒退时，重新启动整条 SLAM 链路。在线 SLAM 使用 `odometry:=external`，由基座适配器提供 `odom → base_link`。选择底盘 EKF 时，这段 TF 则由 EKF 提供。整车配置适用于单车根命名空间。直接使用独立入口部署多个命名空间时，需逐车配置唯一的 frame ID 并核对 TF 与话题连接。

### 地图保存与续建

Nav2 Map Saver 保存 `.yaml` 与 `.pgm` 栅格文件，供 RViz2 和 Map Server 查看及有图定位。SLAM Toolbox 将约束、位姿和扫描存成同前缀的 `.posegraph` 与 `.data`，用于续建。续建用旧地图中的近似基座位姿 `[x, y, yaw]`，单位为米、米、弧度。入口验证文件对，恢复过程收到本轮 SLAM Toolbox 的有效旧栅格后才放行新 scan，超时后关闭本次启动。地图 YAML 与图片按 YAML 所声明的路径关系一起部署。[地图保存与续建](../src/slam_bringup/README.md#从位姿图继续建图)

## Nav2 模式与参数

| 模式 | 定位与地图来源 | 典型用途 |
| --- | --- | --- |
| `slam` | 由外部 SLAM 提供地图和 `map → odom`，默认整车入口消费 `/odometry`、`/scan` 和 `/map`。就绪节点以可靠的 transient-local QoS 订阅带有对应 frame 的 OccupancyGrid。也可通过 `slam_launch` 挂接自包含的 SLAM 启动文件，接收统一的 `namespace` 和 `use_sim_time`。 | 边建图边导航。 |
| `mapped` | Map Server 加载地图 YAML，AMCL 根据设置的初始位姿和扫描提供定位。 | 使用保存的地图定位和导航。 |
| `mapless` | 以 `odom` 为全局坐标，使用滚动代价地图。默认全局窗口为 12 × 12 m。 | 滚动窗口内的局部目标导航。 |

整车配置通过 `nav2.mode` 选择模式，默认为 `slam`。有图定位设置 `nav2.mode: mapped`，并在 `nav2.map` 引用 `../data/maps/site.yaml` 这样的栅格图路径。独立的 `navigation.launch.py` 支持底盘 EKF，可将 `tracer/odom` 转成 `odometry/filtered` 并发布基座 TF。接入其他里程计或仿真器时，以 `odometry:=external` 启动独立入口，并用 `robot_file` 指定实际话题。Tinker 默认车型的 footprint 约为 0.95 × 0.50 m。无图模式的目标须处于滚动窗口内，并留出车体余量。该模式默认将未知区域初始化为空闲，实车有效距离取决于传感器观测、车速和制动距离。

Nav2 使用基础配置与小范围覆盖合成运行参数，顺序如下。

1. 加载 `nav2.yaml` 与所选控制器 `controllers/dwb.yaml` 或 `controllers/mppi.yaml`。
2. 按需合并 `features/tracking.yaml`，再合并对应的 `modes/*.yaml`。
3. 有图模式合并 `localization.yaml`，再并入 `ekf.yaml` 参数。EKF 节点按启动时选择的里程计来源决定是否启动。
4. 如选择 STVL，合并 `layers/stvl.yaml` 并替换障碍层插件。使用本机安装的 `spatio_temporal_voxel_layer`，默认障碍层为局部 VoxelLayer 和全局 ObstacleLayer。
5. 应用用户 `overrides`，展开机器人文件中的坐标系、话题和 footprint，最后写入本次运行的时钟模式和地图路径。

字典递归合并，列表整体替换。`config_dir` 可指向其他配置包，`robot_file` 单独定义一台机器的坐标系、话题和外形。`render_config` 用于查看合成结果，实际 launch 在临时目录生成参数和默认行为树副本，并在退出时清理。Humble 的 `RemovePassedGoals` 在默认行为树启动前显式绑定坐标系，自定义行为树也应与导航模式使用同一组 frame。

普通导航使用 `FollowPath` 和 `general_goal_checker`。跟随行为树使用共用的 `Tracking`、`TrackingCruise` 和 `tracking_goal_checker`，最终停靠由终止型行为树处理。视觉跟随、任务编排由各自的上层包负责。控制器和恢复行为的速度统一走 `cmd_vel_nav → velocity_smoother → cmd_vel`。

启动前检查运行包和文件。默认先等待近期 scan、有效 frame 的里程计、连通的 TF 与当前模式所需地图，再启动导航节点。启动后通过生命周期检查确认节点激活。输入和激活使用墙钟超时，关键进程异常退出会关闭同一 launch 内的节点。手动管理导航生命周期用 `autostart:=false`，只调试启动本身时可显式使用 `wait_for_inputs:=false`。[Nav2 启动实现](../src/navigation_bringup/navigation_bringup/bringup.py)

## Map Studio 与 RViz2

RViz2 与命令行提供完整的建图查看、保存、重载和续建工作流。Map Studio 在同一套 ROS 接口上提供网页编辑、命名位姿、建图控制和定位，读取同一份 `config/robot.yaml` 并默认使用 `data/maps/`。Map Studio 实车工作流管理自己的底盘、雷达、SLAM 或定位进程，切换到该工作流前结束手动实例，保持 scan、map 与各段 TF 的发布者唯一。服务默认监听本机 `127.0.0.1:9080`，远程可经 SSH 端口转发访问。地图浏览与编辑可用独立的 `--no-ros` 模式。[Map Studio 使用说明](../src/map_studio/README.md)
