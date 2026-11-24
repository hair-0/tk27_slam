# slam_bringup

独立的 ROS 2 Humble 建图编排包，不依赖 navigation_bringup/navigation_config。
各入口可分别启动：

- `mapping.launch.py`：只启动 slam_toolbox，外部提供 scan 和基座 TF。
- `odometry.launch.py`：启动一种里程计算法和基座适配节点。
- `scan.launch.py`：裁剪车体点，将算法去畸变点云转换为基座坐标系的 LaserScan。
- `slam.launch.py`：组合上述三层，完成建图链路编排。
- `mid360.launch.py`：启动外部 Livox 驱动的 MID360 节点，提供原始传感器消息。
- `rviz.launch.py`：在独立终端查看栅格图、LaserScan 和 TF。

FAST-LIO2 和 KISS-ICP 各有独立算法包；坐标适配在 odometry_adapter 包。
[实机验收步骤](../../docs/VALIDATION.md#实机保存与导航) · [迁移计划](../../docs/Migration.md#上车前与实车验收计划)

## 构建

安装 Humble、slam_toolbox、pointcloud_to_laserscan、两套里程计后端的系统依赖和独立 Livox 驱动。
从 `tk27_slam` 根目录构建并加载 `install/setup.bash`。`slam_bringup` 自带配置和 RViz2 预设，
通过 ROS 包的 share 目录加载。`mapping.launch.py` 可直接消费外部 scan 和基座 TF。
[系统依赖](../../docs/setup.md#ubuntu-2204-系统依赖) · [标准构建](../../docs/setup.md#构建工作区)
来源和变更记录见 [FAST_LIO_MIGRATION.md](../../docs/FAST_LIO_MIGRATION.md)、
[cleanup.md](../../docs/cleanup.md)、
[KISS_ICP_MIGRATION.md](../../docs/KISS_ICP_MIGRATION.md)。

## 共用启动配置

单车实机从项目的 `config/robot.yaml` 读取雷达、SLAM、RViz2 和 Nav2 参数。先加载 `install/setup.bash`，
再按功能启动 `ros2 launch navigation_bringup profile.launch.py component:=slam` 等组件。
用 `slam.backend` 选择后端，在 `slam.mount_file` 中引用 `config/local/` 内的实车标定。
有图定位和无图导航使用 `component:=odometry` 与 `component:=scan` 提供输入。下列独立入口可用于单模块调试。
[准备整车配置](../../docs/setup.md#整车配置) · [启动命令](../../README.md#by-hand)

## MID360

在独立终端复用 Livox underlay 的驱动可执行文件。

```bash
ros2 launch slam_bringup mid360.launch.py config_path:="$TK27_SLAM_ROOT/config/local/MID360_config.json"
```

入口检查 JSON 文件，使用 `livox360` frame 按 10 Hz 发布 `/livox/lidar`，同时发布 `/livox/imu`。
它只启动驱动节点，基座适配器负责安装 TF，scan 层负责发布 `/scan`。
旧 `driver.launch.py` 已包含雷达、scan 与安装 TF，实机建图用独立的 MID360 入口替换这部分。

## 独立里程计

外部驱动提供原始 Livox PointCloud2 与 IMU 后：

```bash
ros2 launch slam_bringup odometry.launch.py
ros2 launch slam_bringup odometry.launch.py backend:=kiss_icp
```

入口公开 `backend`、`params_file`、`mount_file`、`namespace`、`use_sim_time`。
backend 为 fast_lio（默认）或 kiss_icp；只启动被选中的一种算法。
params_file 留空时分别选择 config/fast_lio.yaml 或 config/kiss_icp.yaml；
自定义算法 YAML 和组合入口的 SLAM YAML 使用单个 `/**: ros__parameters:`，避免节点专用段覆盖启动检查。
文件不存在或结构错误会报告。

默认输入 `/livox/lidar`，FAST-LIO 另外输入 `/livox/imu`。
原始点云保留 XYZ、tag/line/timestamp 等字段。两者的默认时间为绝对纳秒，
数据源变化必须明确修改单位和绝对/相对标志。
FAST-LIO 原生输出 `/fast_lio/odometry`，child 为 IMU 坐标系；
KISS 原生输出 `/kiss_icp/odometry`，child 为雷达消息坐标系。

两者共用 `/odometry` 基座输出：位姿参考 odom，速度参考 base_link，
原消息时间保持不变。适配同时转换位姿、速度及完整 6×6 协方差，
包括旋转安装与角速度产生的速度杠杆效应。KISS 的速度由相邻位姿推算，
协方差是配置的启发值；不能等同于经过标定的融合里程计。

## 安装配置与 TF

`config/robot_mount.yaml` 是 frame ID 和基座到雷达安装关系的来源。
默认沿用旧 driver 的 `base_link -> livox360`：平移 [0.12, 0, 0.25] m，旋转为单位四元数。
这是历史安装基线，未重新测量。四元数顺序 x/y/z/w，矩阵为行优先。

FAST-LIO 还从所选算法 YAML 读取 LiDAR 到 IMU 的 extrinsic_T/R，计算
`T_base_imu = T_base_lidar × inverse(T_imu_lidar)`。
当前基线得到 IMU 相对基座平移 [0.131, 0.02329, 0.20588] m，
基座适配和点云转换共用这组外参。标准入口固定 `mapping.extrinsic_est_en: false`，
使 FAST-LIO 去畸变使用的 LiDAR–IMU 外参与适配器发布的静态 TF 一致。

标准入口关闭算法动态 TF；适配节点唯一发布 `odom -> base_link`，
并从同一组安装参数发布 `base_link -> livox360`，FAST-LIO 模式另发布
`base_link -> lidar_odom_base`。不要另行启动重复安装 TF 或旧里程计 TF。
原生里程计 child frame 保留传感器语义，不只改名为 base_link。

两套后端都会检查外部驱动或 rosbag 的雷达 frame 是否与 mount 文件中的 lidar 一致。
例如旧 `msg_MID360_launch.py` 使用 laser/20 Hz，旧综合雷达入口使用
livox360/10 Hz；不要假定二者相同。根据实际输入调整 mount 和 scan_time，
只启动所需的原始驱动，不启动旧综合入口的 scan 和安装 TF。

## scan 与组合建图

```bash
ros2 launch slam_bringup scan.launch.py backend:=fast_lio

# 实机组合建图，选择一个后端
ros2 launch slam_bringup slam.launch.py backend:=fast_lio use_sim_time:=false
# 切换到 KISS-ICP 前先停止上一轮
ros2 launch slam_bringup slam.launch.py backend:=kiss_icp use_sim_time:=false
```

scan 层默认消费 `/fast_lio/cloud_registered_body` 或 `/kiss_icp/cloud`。
这是去畸变的当前帧，时间分别是 FAST-LIO 的扫描结束时间和 KISS 的扫描中点，
与对应里程计时间一致。配准用的稀疏关键点不作为 scan 默认输入。
Tinker 的 `body_crop` 配置用基座坐标系的 `min` 和 `max` 定义一个闭区间盒子。
裁剪节点按点云时间戳查 TF，剔除盒内点，向 `slam/cloud_cropped` 发布保留时间戳的基座 XYZ 点云。
没有对应 TF、布局错误或裁剪后没有有效点的帧会跳过并记录日志，避免将空点云交给
Humble 的扫描转换器。其他机器人可在自定义 mount 文件中省略 `body_crop`，直接让扫描
转换器消费去畸变点云。[Humble 扫描转换器实现](https://github.com/ros-perception/pointcloud_to_laserscan/blob/humble/src/pointcloud_to_laserscan_node.cpp)
扫描转换器的 target_frame 使用 mount 中的 base，输出相对话题 scan。

scan.yaml 保留旧高度区间、前向角度区间和距离基线，scan_time 为名义 10 Hz 周期。
这些参数及车体包围盒尚待实机测量和验证。
FAST-LIO 默认关闭累计地图发布与 PCD 保存，保留有上限的轨迹和当前帧点云。
KISS 单独启用当前帧，关键点/局部地图诊断默认关闭。

组合入口公开 backend、odometry_params_file、mount_file、scan_params_file、
slam_params_file、namespace、use_sim_time。它检查 SLAM 的 base/odom frame 与
安装配置一致，scan_topic 为相对 scan，并检查所选算法的当前帧发布已启用。
任一关键进程意外退出时，launch 报出进程名和退出码并以失败状态关闭整条链路。
独立 MID360 终端使用相同的退出语义。

纯建图入口保留：

```bash
ros2 launch slam_bringup mapping.launch.py
```

它公开 params_file、namespace、use_sim_time 和续建参数；mode 固定 mapping。
输入 scan、odom 到 base 的 TF 及 scan frame 安装 TF，输出 map、map_metadata、map -> odom。
SLAM 配置从旧 slam_params.yaml 的 slam_toolbox 段迁入，数值基线保持原值；
移除旧无效 QoS 覆盖，话题改为相对名称。纯建图不订阅 Odometry 消息。

## RViz2 看图与保存

启动 `slam.launch.py` 或 `mapping.launch.py` 后，在装有 RViz2 的终端加载同一个 ROS 工作区并打开查看器。
默认俯视图以 `map` 为固定坐标系，订阅 `map` 和 `scan`，同时显示 TF。
晚启动时 Map 使用可靠、Transient Local 的 QoS 接收最新栅格图，LaserScan 使用 Best Effort。

```bash
ros2 launch slam_bringup rviz.launch.py

# 回放的 SLAM 在 robot1 命名空间，并使用录包 /clock 时
ros2 launch slam_bringup rviz.launch.py namespace:=robot1 use_sim_time:=true
```

自定义 SLAM 话题或地图坐标系时，传入实际的 `map_topic`、`scan_topic`、`map_frame`。
可用 `rviz_config` 指定自己的配置文件。ROS 域和 `use_sim_time` 跟建图端一致。
检查 Map 和 Laser Scan 的状态，核对 `map → odom → base_link`，再确认墙面和扫描轮廓对齐。
开发机有可直接运行的 45 秒房间样本，合成地图、scan 和 TF 已通过 ROS 2 回放。
真实 Map Saver 和 Map Server 的保存重载已通过，实际窗口按
[开发机回放样本](../../docs/VALIDATION.md#开发机回放样本) 验收。

在建图主机用新的文件前缀保存。示例与 Map Studio 共用地图目录，栅格用于查看和定位，位姿图用于续建。
有 namespace 时，在地图话题和序列化服务前加对应前缀。

```bash
map_base="${MAP_STUDIO_MAPS_DIR:-$TK27_SLAM_ROOT/data/maps}/tinker_loop"
mkdir -p "$(dirname "$map_base")"
ros2 run nav2_map_server map_saver_cli -t /map -f "$map_base" --fmt pgm --mode trinary
ros2 service call /slam_toolbox/serialize_map slam_toolbox/srv/SerializePoseGraph \
  "{filename: '$map_base'}"
ls -l "$map_base".yaml "$map_base".pgm "$map_base".posegraph "$map_base".data
```

保存后可用同一套 RViz2 视图验收栅格文件。先停掉发布 `/map` 的建图进程，再在独立终端启动 Map Server。
以下用前面保存的 `tinker_loop.yaml`，也可替换为合成样本的 `room.yaml` 或回放时另存的栅格 YAML。

```bash
map_base="${MAP_STUDIO_MAPS_DIR:-$TK27_SLAM_ROOT/data/maps}/tinker_loop"
ros2 run nav2_map_server map_server --ros-args -p yaml_filename:="${map_base}.yaml"
```

在另一个终端激活 Map Server，然后打开 RViz2。只查看静态地图时可在 Displays 中取消 Laser Scan 和 TF。

```bash
ros2 lifecycle set /map_server configure
ros2 lifecycle set /map_server activate
ros2 launch slam_bringup rviz.launch.py
```

## 从位姿图继续建图

`mapping.launch.py` 和组合 `slam.launch.py` 都接受 `pose_graph` 和 `start_pose`。
`pose_graph` 接受保存时的文件前缀或 `.posegraph` 路径，同目录需有同名前缀的 `.data`。
`start_pose` 是机器人基座在旧 map 中的近似 `[x, y, yaw]`，单位为米和弧度。
使用整车配置时，可将 `config/robot.yaml` 复制为 `config/resume.yaml`，在副本中填写
`slam.pose_graph`（例如 `../data/maps/site`）和 `slam.start_pose`，以 `config_file:=config/resume.yaml component:=slam` 启动。
直接调试底层入口时可传入同一地图的绝对路径。

```bash
ros2 launch slam_bringup slam.launch.py \
  pose_graph:="$TK27_SLAM_ROOT/data/maps/site" \
  'start_pose:=[1.2, -0.4, 1.57]'
```

续建使用单个 `/**: ros__parameters:` 的 SLAM 配置。启动先检查文件对和起始位姿，
收到本次 `slam_toolbox` 从旧图生成的有效栅格地图后才转发 scan。60 秒墙钟内未收到地图时，
launch 报错并退出。第一帧 scan 到来后再核对 `map → base_link`，确认机器人对齐后开始扩建。
两个参数均留空时直接进入新建图流程。[Humble 位姿图加载实现](https://github.com/SteveMacenski/slam_toolbox/blob/humble/src/slam_toolbox_common.cpp)

## namespace、回放及验证

namespace 影响相对输入/输出。例如 robot1 下输出 /robot1/odometry、/robot1/scan、/robot1/map。
默认输入也变为 /robot1/livox/lidar、/robot1/livox/imu；外部驱动仍在根 namespace 时，
在算法 YAML 中使用绝对输入名。TF 和 /clock 保留全局接口，frame ID 不自动加前缀。
多机器人需匹配修改 mount 与 slam YAML 的 frame ID。

实时 MID360 使用 `use_sim_time:=false`。开发机按需回放时，播放器发布 `/clock`，建图链和 RViz2 使用 `use_sim_time:=true`。
时间倒退或 KISS 丢失配准时退出，
需要重启整条链路，不支持保留原状态向过去跳转或循环播放。

单机器人 SLAM 与 Nav2 联调使用根 namespace。两套后端的回放对比及实机检查见
[SLAM 验收流程](../../docs/VALIDATION.md#slam-迁移验收)。
