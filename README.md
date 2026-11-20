# tk27_slam

面向机器人主控 Ubuntu 22.04 与 ROS 2 Humble 的建图和导航工作区。源码可在远程开发机编辑，
主控在自己的工作目录构建和运行。MID360、相机和底盘使用独立的硬件驱动。

## 迁移进度

SLAM 源码主线、两个后端和 Nav2 接线已迁入。开发机已构建并验证过 `tk27_slam` 七个包和独立 Livox 驱动 underlay。
两套后端均已通过合成建图、栅格图保存重载和位姿图恢复扩建。下一步在机器人主机重建工作区，
用实时 MID360 数据确认 RViz2 地图、scan 和 TF，再验收 Nav2 在线导航、保存图定位和现场续建。
如需在开发机复测同一路段或对比后端，可在实机联调时额外录制原始点云和 IMU。

- [迁移计划和完成条件](docs/TODO.md)记录下一步的执行顺序和依赖。
- [验收记录](docs/VALIDATION.md)提供开发机构建、RViz2 回放、保存重载、双后端和实机的复现命令。
- [迁移记录](docs/MIGRATION.md)记录 `tk26_navigation` 到新工作区的功能映射和来源。
- [Map Studio 使用与联调](src/map_studio/README.md)记录浏览器路径。地图基础验收使用
  [RViz2 和命令行](src/slam_bringup/README.md#rviz2-看图与保存)。

## 结构

```text
src/
  fast_lio/                现有 FAST-LIO2 算法，已做首轮输入/输出及资源修复
    src/、include/          算法与 IKFoM / ikd-Tree
    msg/、config/、launch/  消息及旧算法资源
  kiss_icp/                备选 KISS-ICP：ROS wrapper 与随包 C++ core
  odometry_adapter/        传感器到基座的位姿/速度/协方差转换与 TF
  map_studio/              建图控制、保存、续建接口和地图/位姿界面
  slam_bringup/             独立建图、里程计和 MID360 启动入口
    launch/                mapping、odometry、scan、slam、mid360、rviz
    rviz/                  地图、LaserScan 与 TF 预设
    config/                算法、安装外参、车体裁剪、scan 与 slam_toolbox 参数
  navigation_bringup/       通用启动、输入检查、生命周期检查、行为树
    navigation_bringup/    纯配置合成逻辑与 ROS 启动逻辑分开
    launch/                navigation.launch.py、slam.launch.py、profile.launch.py
    behavior_trees/        普通导航、多点导航、跟随、最终停靠
    test/
  navigation_config/        仅数据，不包含 Python 启动逻辑
    config/
      nav2.yaml             共用 Nav2 参数
      controllers/          dwb.yaml、mppi.yaml
      features/             tracking.yaml（两个导航控制器共用）
      modes/                mapped、mapless、slam 的小范围覆盖
      robots/               坐标系、话题、机器人外形
      profiles/             整车启动 YAML 示例
      layers/               可选 STVL
      localization.yaml     AMCL / map_server
      ekf.yaml              可选里程计融合
tools/                      SLAM 接口观察、隔离导航验证和故障检查
docs/                       迁移边界、验证记录、来源校验值
```

配置顺序：共用参数 → 控制器 → 可选跟随 → 模式 → 定位/EKF →
可选 STVL → 用户 overrides → 机器人字段展开 → 运行时 use_sim_time/map。
字典递归合并，列表整体替换。配置合成不修改源文件。
`config_dir` 可指向另一个独立配置包；更换机器人只需替换 `robot_file`。
临时参数和默认行为树在 launch 退出时清理，不写回安装目录。

## 构建

主控和开发机使用同一套 colcon 命令，在各自的 `tk27_slam` 下生成 `build/`、`install/` 和 `log/`。
部署时传输源码，在主控本地重新生成这三个目录。使用已准备好的独立 Livox 驱动安装目录，
示例采用与 `tk27_slam` 同级的 `livox_ws/install`。工作区可放在任意可写位置。
[主控系统依赖](docs/VALIDATION.md#ubuntu-2204-系统依赖) · [独立 Livox 工作区](docs/FAST_LIO_CLEANUP.md#独立-livox-工作区)

在干净 Bash 终端进入 `tk27_slam` 根目录。先加载 Humble 和独立驱动，再构建本工作区。

```bash
source /opt/ros/humble/setup.bash
livox_install="$(realpath ../livox_ws/install)"
source "$livox_install/local_setup.bash"
ros2 pkg prefix livox_ros_driver2
colcon build --base-paths src
source install/setup.bash
```

已有独立驱动安装时，把 `livox_install` 设为主控上的实际安装前缀。构建成功后，新运行终端可直接加载
本机生成的 `install/setup.bash`。确认 `fast_lio`、`kiss_icp`、`slam_bringup` 和 `navigation_bringup`
都来自本机的 `tk27_slam/install`。如需 Map Studio，在 colcon 构建前先打包网页。
[包来源核对](docs/VALIDATION.md#构建与录包) · [Map Studio 构建](src/map_studio/README.md#安装与运行)

FAST-LIO 和 KISS-ICP 的算法运行在 CPU 上。主控的 RViz2 使用实际桌面会话的 OpenGL，远程开发时也可在
有图形环境的 ROS 终端查看同一 ROS 图。 [SLAM 验收流程](docs/VALIDATION.md#slam-迁移验收)

可选 `dynamic_layer:=stvl` 需要另行提供 `spatio_temporal_voxel_layer`；
缺失时启动前报错，不静默降级。默认 `obstacle` 保留旧版局部 VoxelLayer、
全局 ObstacleLayer。相机/点云源可通过代价地图参数 overlay 接入。

## 启动

### 用整车配置启动

主控上每辆车维护一份 `robot.yaml`。加载本机的 `install/setup.bash` 后，将随包示例复制到可写的配置目录。

```bash
robot_config="$HOME/.config/tk27_slam/robot.yaml"
mkdir -p "$(dirname "$robot_config")"
cp -n "$(ros2 pkg prefix --share navigation_config)/config/profiles/tinker.example.yaml" "$robot_config"
```

用编辑器填写该车的 `mid360.config_path`，按需设置 `slam.backend`、`slam.mount_file` 和 `nav2.robot_file`。
文件可写绝对路径，或写相对于 `robot.yaml` 的路径。示例注释列出了配置项及其默认来源。
[整车配置示例](src/navigation_config/config/profiles/tinker.example.yaml)

先独立启动底盘驱动。下面各行分别在已加载同一工作区、设置好 `robot_config` 的终端运行。
在 RViz2 核对地图、scan 和 TF 后，再启动在线 Nav2。

```bash
ros2 launch navigation_bringup profile.launch.py config_file:="$robot_config" component:=mid360
ros2 launch navigation_bringup profile.launch.py config_file:="$robot_config" component:=slam
ros2 launch navigation_bringup profile.launch.py config_file:="$robot_config" component:=rviz
ros2 launch navigation_bringup profile.launch.py config_file:="$robot_config" component:=nav2
```

这个入口用于根命名空间下的单车。实机的 `common.use_sim_time` 为 `false`。回放时可复制一份配置并设为
`true`，启动 SLAM 和 RViz2，再由播放器提供原始话题和 `/clock`。算法、外参和 Nav2 参数继续各自在原有 YAML 中维护。
[实机验收步骤](docs/VALIDATION.md#实机保存与导航) · [双后端回放](docs/VALIDATION.md#两套后端回放)

### 有图定位和无图导航

有图和无图导航使用机器人 profile 指定的扫描和里程计话题。默认 EKF 从 `tracer/odom` 融合底盘里程计。

有图定位导航（必须指定地图，保留地图 YAML 与图片的相对关系）：

```bash
ros2 launch navigation_bringup navigation.launch.py \
  mode:=mapped map:=/absolute/path/site.yaml rviz:=true
```

AMCL 激活后需设置初始位姿；输入检查最多等待 60 秒，可调整
`input_timeout:=120`。输入就绪后 Nav2 才启动。

无图导航：

```bash
ros2 launch navigation_bringup navigation.launch.py mode:=mapless
```

切换 MPPI：追加 `controller:=mppi`。关闭跟随扩展：追加 `tracking:=false`。
默认启动 EKF，以旧底盘的 `tracer/odom` 生成 `odometry/filtered` 和
`odom → base_link`；旧底盘当前没有广播此 TF。已有 FAST-LIO、仿真器或
其他里程计节点提供此 TF 时，应设 `odometry:=external`，并通过
`robot_file` 指定它实际发布的话题，避免两个节点争用 TF。

仿真及其他机器人：

```bash
ros2 launch navigation_bringup navigation.launch.py \
  mode:=mapless odometry:=external use_sim_time:=true \
  robot_file:=/absolute/path/my_robot.yaml namespace:=robot1
```

机器人配置示例见 `src/navigation_config/config/robots/tinker.yaml`。
话题使用相对名称，以便 namespace 生效；TF frame ID 不随 namespace 自动改变，
多机器人请在各自 profile 中提供唯一 frame ID。默认 footprint 采用旧项目共享
机器人配置中的 0.95 × 0.5 m 外形，未沿用旧导航 YAML 内较小的字面量。

输出链路统一为：
`controller_server / behavior_server → cmd_vel_nav → velocity_smoother → cmd_vel`。
恢复行为与普通控制器均经过速度平滑。

## SLAM 入口

纯建图使用新增的独立包：

```bash
ros2 launch slam_bringup mapping.launch.py
```

该入口只启动 slam_toolbox，由外部提供 scan 与里程计 TF；
建图配置、输入约定和本次验证边界见 [slam_bringup/README.md](src/slam_bringup/README.md)。
独立 FAST-LIO2 里程计使用：

```bash
ros2 launch slam_bringup odometry.launch.py
```

默认消费原始 `/livox/lidar` 和 `/livox/imu`，原生 IMU 里程计为 `/fast_lio/odometry`；
适配节点发布 `/odometry`（真实 base_link）和唯一的 `odom → base_link`。
切换备选算法追加 `backend:=kiss_icp`；其原生雷达里程计为 `/kiss_icp/odometry`。
安装外参在 `robot_mount.yaml`，包含旧工程的安装基线，尚需实测确认。

底盘和相机各自独立启动。实机 SLAM 使用独立 MID360 驱动，使 scan 和安装 TF 各有一个发布者。
栅格图和位姿图保存到独立的数据目录，默认示例使用 `~/.local/share/tk27_slam/maps`。
已有 `.posegraph` 和 `.data` 时，在整车配置中填写 `slam.pose_graph` 和 `slam.start_pose`。
[地图保存与重载](src/slam_bringup/README.md#rviz2-看图与保存) · [继续建图](src/slam_bringup/README.md#从位姿图继续建图)

在线 Nav2 使用 SLAM 发布的地图和 `map → odom`。替换整条 SLAM 链路时，可挂接自包含的 launch。

```bash
ros2 launch navigation_bringup slam.launch.py \
  slam_launch:=/absolute/path/slam_adapter.launch.py odometry:=external
```

适配器接收 `namespace`、`use_sim_time`，自行管理算法与参数，并发布：
带时间戳的 map（OccupancyGrid、可靠且 transient-local）、`map → odom`。
由 odometry 选项确定 `odom → base_link` 的唯一发布者。
导航入口会等待 `/odometry`、`/scan`、`/map` 和对应 TF。旧测试环境曾用合成 SLAM 输入验证 Nav2。
实时建图与 Nav2 的联动在机器人主机验收。 [实机验收步骤](docs/VALIDATION.md#实机保存与导航)

## 无图模式边界

全局与局部代价地图都滚动，全局为 12 × 12 m；导航目标使用 profile 的 odom frame。
不加载静态地图、不启动 AMCL、不伪造 map → odom。
它提供局部目标规划、避障和执行，不等同于全局探索或无漂移的长距离导航。

目标需处于当前滚动窗口可规划范围内，通常距机器人小于 6 m，并为 footprint 留余量。
更远的任务由上层拆为局部子目标；长期保存地点或绕大型障碍需要 SLAM/全局地图。
当前 `track_unknown_space: false` 将尚未观测区域初始化为空闲，不能把计划路径理解成
已经被传感器验证安全的走廊。真实环境须按传感器范围、速度与制动距离验证。

## 参数与行为树

```bash
ros2 launch navigation_bringup navigation.launch.py --show-args
ros2 run navigation_bringup render_config --mode mapless --controller mppi
```

`render_config` 输出参数合成结果，不启动节点。实际 launch 还会生成默认 BT 的
临时副本，给 Humble 的 RemovePassedGoals 显式绑定当前 frame；该节点不会自动
继承 bt_navigator 的 global_frame。用户 per-goal 自定义 BT 需自行遵守对应 frame。

保留原 `behavior_trees/*.xml` 名称，原跟随调用方仍可设置 action 的 behavior_tree。
普通导航明确指定 FollowPath/general_goal_checker；连续跟随使用 Tracking/
TrackingCruise 与 tracking_goal_checker，最终停靠使用终止型行为树。
跟随执行器、视觉追踪和任务编排属于其他包，本阶段没有搬入。

生产入口默认执行 fresh scan/odom + TF/map 输入检查、Nav2 激活超时检查、
关键进程退出时整体关闭。手动生命周期管理使用 `autostart:=false`；
只做启动调试时可用 `wait_for_inputs:=false`，该选项不代表输入条件已满足。


