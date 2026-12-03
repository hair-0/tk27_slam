# 验证

这里记录开发环境的构建、回放结果和 Ubuntu 22.04 主控的验收步骤。实车结果在主控验收后补录。
[迁移计划](Migration.md#上车前与实车验收计划)

2026-10-13 的导航运行检查在 tksrv 完成，使用 ROS_DOMAIN_ID=187–197 中的隔离域、
ROS_LOCALHOST_ONLY=1、namespace=clean_test（失败测试用 failure_test），
使用脚本生成的 scan/odometry/TF/map。
没有连接真实底盘，没有向生产 ROS 图发送导航目标或速度。

## 重现

在装有完整 Nav2 的 Humble 主机复现。从 `tk27_slam` 根目录构建并运行。 [构建步骤](setup.md#构建工作区)

```bash
source install/setup.bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest -q src/navigation_bringup/test

export ROS_DOMAIN_ID=187 ROS_LOCALHOST_ONLY=1
python3 tools/smoke_navigation.py --mode mapless --controller dwb
```

tksrv 用户 Python 中 anyio 的 pytest 插件与系统 pytest 不兼容；
关闭第三方插件自动加载即可运行本项目测试，没有修改系统 Python 环境。

smoke_navigation.py 在隔离域内启动真实 Nav2 进程，以简单差速运动模型消费
cmd_vel、发布 scan/odom/TF，并验证：
- 7 个导航生命周期节点均 active；
- ComputePathToPose 生成路径；
- NavigateToPose 单点 action 完成且模拟位姿确实移动；
- NavigateThroughPoses 多点 action 完成；
- SIGINT 后子进程在期限内退出。

mapped 模式使用生成的房间地图和真实 AMCL；slam 模式仅模拟 SLAM 输出接口，
不验证任何 SLAM 算法。模拟器没有逼真的物理、传感器噪声或障碍物碰撞，
这些检查证明软件链路可工作，不证明实车避障/制动性能。

## 2026-10-13 结果

| 检查 | 结果 |
| --- | --- |
| colcon build，两个包，仅系统 Humble 下层 | 通过 |
| 配置、模式、BT 坐标系、控制器周期、EKF 类型等测试 | 35 passed |
| mapless × DWB / MPPI | 均通过 |
| mapped × DWB / MPPI（真实 AMCL） | 均通过 |
| slam × DWB / MPPI（模拟地图与 TF 提供方） | 均通过 |
| mapless + DWB + 默认 EKF | 通过 |
| 6 个 tracking*.xml，实际加载并执行 | 连续型保持运行且可取消；final 型成功终止 |
| 缺地图、缺 STVL、无效模式 | 进程启动前非零退出 |
| 无输入且暂停仿真时钟 | 墙钟超时退出，未启动 controller_server |
| 错误控制器插件导致激活失败 | 生命周期检查超时并关闭 launch |
| 旧参考参数与 BT 校验值 | 11 个文件均未变化 |

最终正常链路全部通过子进程退出检查。启动查询增加请求超时重试，
避免发现服务早期丢失响应后无限等待。测试清理只向自己的 launch 父进程
发送 SIGINT，由 launch 负责有序关闭子进程。

最终的 mapless DWB 测试也执行了全部跟随行为树检查。

扩展重现命令：

```bash
python3 tools/smoke_navigation.py --mode mapless --controller dwb --odometry ekf
python3 tools/smoke_navigation.py --mode mapless --controller dwb --tracking-bts
python3 tools/check_failures.py
```

这些命令需先设置独立 ROS_DOMAIN_ID >= 100 和 ROS_LOCALHOST_ONLY=1；
脚本在未显式隔离时拒绝启动。

## SLAM 迁移验收

系统依赖、Livox 驱动构建和 Map Studio 安装见 [环境准备](setup.md)。

### 依赖安装后复验

2026-11-19 在 Ubuntu 22.04 / Humble 开发环境完成以下合成输入测试。

| 检查 | 实际结果 |
| --- | --- |
| KISS-ICP 构建和 CTest | `kiss_icp_node` 构建通过，`kiss_input_test` 通过 |
| KISS-ICP 组合建图 | 12 帧合成点云产生 12 帧基座里程计、10 帧有匹配 TF 的 scan 和 2 张栅格图，五个子进程正常退出 |
| Map Saver 与 Map Server | 保存回放中的 120×80 栅格，重载后网格值、分辨率和原点一致。房间样本和旧图 `1104` 均成功加载 |
| 位姿图保存和续建 | 序列化合成扫描生成的位姿图，重启恢复地图后放行 19 帧新扫描，可使用新前缀另存 |
| RViz2 窗口 | 可找到并启动安装后的 RViz2，开发会话的图形显示连接被拒绝。窗口和图面在可访问的图形会话复验 |

### FAST-LIO 构建与启动复验

独立 Livox 工作区使用锁定的 SDK2 和旧工程对应提交的 Humble 驱动，核对
`livox_ros_driver2_node`、`CustomMsg` 接口和 SDK2 动态库加载路径。
加载这一层后，`fastlio_mapping` 构建安装到 `tk27_slam/install/fast_lio`，`fast_lio_runtime_test` 通过。
[独立 Livox 工作区](setup.md#独立-livox-工作区)

初次运行 `slam.launch.py backend:=fast_lio` 时发送 15 帧带逐点时间戳的合成点云和 211 条 IMU 消息，
收到 12 帧基座里程计、11 帧有匹配 TF 的 scan 和 2 张有效栅格，五个子进程正常退出。

### 标准目录重建复验

2026-11-20 在 Ubuntu 22.04 / Humble 开发环境以标准目录重新构建独立 Livox 驱动和 `tk27_slam` 七个包。
从工作区外加载当时本机的 `install/setup.bash` 后，包来源、SDK2 动态库、launch 参数、RViz2 预设、
Nav2 参数合成和 Map Studio 静态资源通过检查。安装目录使用实际文件。

两套 SLAM 均从安装包启动并回放 27 秒合成样本。FAST-LIO 收到 265 帧 scan，KISS-ICP 收到 269 帧，
各生成 5 张不同栅格图，接口检查通过且进程正常退出。280 项 Python/ROS 测试、4 项 CTest 和 66 项前端测试通过。
本次构建、路径检查和回放报告在开发机完成。

### 共用启动配置复验

2026-11-20 从工作区外加载当时安装的整车入口。用同一份测试 YAML 确认 MID360 得到相对路径解析后的 JSON，
RViz2 得到视图文件和公共时钟参数。两项检查使用替身可执行文件。在线 Nav2 在隔离 ROS 域按 YAML 指定的
时限等待地图、scan、里程计和 TF，超时后返回非零，控制节点未启动。

通过整车入口回放同一份合成录包。FAST-LIO 输出 265 帧 scan，KISS-ICP 输出 269 帧，各产生 5 张不同栅格。
scan 和里程计均能找到同时间戳的 TF，接口报告通过。首次停止 FAST-LIO 时触发了 SIGTERM 升级，用 Linux
pidfd 等待子进程后复测，五个子进程在约 0.22 秒内正常退出。
另用带空格的相对路径和 YAML 中的起始位姿加载已有位姿图，确认收到恢复的栅格图。

298 项 Python/ROS 测试和 4 项 CTest 通过，覆盖配置校验、既有 launch 及 Map Studio 启动和 ROS I/O。
实车雷达、RViz2 画面和 Nav2 完整联动在主控复验。本次检查在开发机完成。
[实机步骤](#实机保存与导航)

### 上车前开发机复验

2026-11-19 使用两份合成 MID360 输入。样本、报告和地图归档为当时的临时产物，已清理；下列为该轮结果记录。
第一份 `synthetic_mid360` 为 27 秒往返轨迹，
包含 269 帧原始布局点云和 2701 条 IMU 消息。按原速在独立 ROS 域分别回放，使用正式 `tools/check_slam.py` 生成报告。

| 后端 | 里程计帧数 | scan 帧数 | 不同栅格数量 | 接口报告 |
| --- | ---: | ---: | ---: | --- |
| FAST-LIO | 265 | 265 | 5 | 通过 |
| KISS-ICP | 269 | 269 | 5 | 通过 |

两份报告的 scan 和里程计都能找到同时间戳 TF，发布者检查通过。每轮使用 Map Saver 和 SLAM Toolbox
保存同一前缀的 `.yaml`、`.pgm`、`.posegraph`、`.data`，均可读取。

续建先验证两个归档在发布新输入前恢复栅格图。纯转向样本能恢复并转发 scan，地图边界未扩展。
Humble 的扫描接收逻辑还检查 XY 平移距离。补验收到图后的平移，用第二份 21 秒样本 `synthetic_turn_and_move`，
沿用原建图参数。两套后端的地图左边界均从 -0.12 m 延伸到 -3.44 m，扩图归档以新前缀保存，
Map Server 成功重载为 249×106 的栅格。Map Studio 的存储层识别出原图和扩图的位姿图文件对。
[SLAM Toolbox Humble 的扫描接收逻辑](https://github.com/SteveMacenski/slam_toolbox/blob/humble/src/slam_toolbox_common.cpp#L474-L518)

缺 `.data` 与损坏归档分别触发启动非零退出，损坏归档未放行 scan。独立 RViz2 launch 的异常退出、
正常退出与主动关闭已用回归测试覆盖。实际入口也用退出码 0 和 7 的替身进程复验。
七个包使用同一次工作区构建通过，279 项 Python/ROS 测试、4 项 CTest 和 66 项前端测试通过。

该轮在开发机验证了 Nav2 配置接线和输入检查，在线导航启动时缺 `nav2_controller`。
Map Studio HTTP 和浏览器流程需要 FastAPI、Uvicorn、httpx 等依赖。
[主控验收顺序](Migration.md#上车前与实车验收计划)

### 项目内配置与短命令复验

2026-11-25 在 Ubuntu 22.04 / Humble 开发环境使用临时构建目录，七个包均构建通过。从工作区外加载安装环境，确认整车配置和 Map Studio 的默认地图目录解析到项目内。用替身进程执行 MID360 和 RViz2 的短命令，确认 JSON 路径、RViz2 预设及时钟参数传递正确，关闭时正常退出。

317 项 Python/ROS 测试和 4 项 CTest 通过，覆盖三种 Nav2 模式的参数、独立里程计和 scan 复用标定，以及 Map Studio 的默认目录与任务配置。Map Studio 的 HTTP 测试需安装 Web 依赖后运行。车上实测见验收计划。[环境准备](setup.md) · [主控验收顺序](Migration.md#上车前与实车验收计划)

### 现场命令复验

2026-12-01 在开发机验证了 `./tk`。

| 检查 | 结果 |
| --- | --- |
| 命令与环境 | 使用替身程序核对 12 个现场命令的参数分发、仓库工作目录和 ROS 域继承。从仓库外也可直接用脚本路径查看帮助。 |
| 状态观察 | 用同一进程内的 ROS 节点和合成发布者核对五个话题的发布者数量，并通过生命周期服务读取控制器状态。 |
| 存图归档 | 三项 pytest 通过，覆盖最终 YAML 引用、缺文件拒绝和路径冲突后的回退。同一进程内完成有类型的位姿图序列化服务请求验证。用 Humble Nav2 Map IO 保存并重载归档里的 PGM 和 YAML。 |

不同进程间的 DDS 发现与服务调用，以及真实 MID360 的建图、存图、录包和行驶，在主控联调时验收。[现场命令](../README.md) · [实机步骤](#实机保存与导航)

从项目根目录复验归档逻辑。

```bash
PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
  python3 -m pytest -q -p no:cacheprovider tools/test_field_ops.py
```

### 构建与录包

在目标机生成并核对本机安装目录，记录系统依赖与源码版本。实时建图按实机步骤直接使用传感器数据。
[目标机构建](setup.md#构建工作区) · [包来源核对](setup.md#加载运行环境) · [实机步骤](#实机保存与导航)

需要在开发机复测或对比后端时，可在联调期间录制原始话题。沿用已经启动的独立 MID360，
先静止供 IMU 初始化，再直行、原地转向并回到起点。检查雷达 frame 为
`livox360`，点云含 `intensity`、`tag`、`line`、`timestamp`，并核对点时间是绝对纳秒，
点云及 IMU 使用同一时间基准。录制结束后用 `ros2 bag info data/bags/mid360_loop` 复核两个原始话题。
保留 bag 路径、录制日期、输入字段和时钟信息。直接查询原始话题前加载本机安装环境。

```bash
ros2 topic echo /livox/lidar --once --field header
ros2 topic echo /livox/lidar --once --field fields
ros2 topic echo /livox/imu --once
./tk record mid360_loop
```

### 两套后端回放

在每个回放终端设置同一个空闲 ROS 域，例如 `ROS_DOMAIN_ID=203` 和 `ROS_LOCALHOST_ONLY=1`。
下面从 `tk27_slam` 根目录执行。先启动观察器、再启动 SLAM，最后启动播放器。
把 `config/robot.yaml` 复制为 `config/replay.yaml`，设置 `common.use_sim_time: true` 和
`slam.backend: fast_lio`。回放由 bag 提供原始点云和 IMU。 [整车配置](setup.md#整车配置)

```bash
# 终端 A
python3 tools/check_slam.py --output log/slam/fast_lio.json --ros-args -p use_sim_time:=true
# 终端 B
ros2 launch navigation_bringup robot_slam.launch.py config_file:=config/replay.yaml
# 终端 C
ros2 bag play data/bags/mid360_loop --rate 1 --clock 100 --topics /livox/lidar /livox/imu
```

回放结束后让节点处理完已接收的帧，再用 Ctrl-C 停止观察器并查看 JSON。停掉 SLAM 后将同一份
配置的 `slam.backend` 改为 `kiss_icp`，将报告输出改为 `log/slam/kiss_icp.json` 并完整重跑。
两轮使用相同原始录包、回放速率、外参、裁剪和建图参数。
记录各自的算法参数、启动日志、关键区段截图和进程资源占用。
回放时用 `ros2 launch navigation_bringup robot_rviz.launch.py config_file:=config/replay.yaml` 启动查看器，核对 Map、Laser Scan 和 TF。
先让地图稳定，再启动一次 RViz2，确认晚加入也能读到最新栅格。
报告检查 frame、递增时间戳、同时间戳的 odom/TF 位姿、scan 到基座 TF 的时间匹配，
并要求收到 `map → odom` 和至少两张内容不同的地图。报告也检查同时发布同一传感器或建图话题的
节点、重复的基座 TF 时间戳及 `odom`/`base_link` 的意外父坐标系。有检查失败时工具返回非零。
频率、最长间隔和录包结束时原始雷达相对输出的时间差按消息时间戳计算，延迟用接收时的 ROS 时间减消息时间戳。
比较前后半程的延迟 P95 可看出积压趋势。末帧 scan 相对最后收到的地图和最后一次图面变化的时间差
分开记录，可区分停止发布与重复发布同一张图。`passed` 表示上面的接口检查通过，延迟和图面变化
指标需要结合录包里的运动及探索区段判断，已知区域内静止时图面可以保持稳定。
首图时间用墙钟，起终点 XY 距离使用里程计。结合 RViz 中的地图和闭环轨迹判断实际效果，
并从 launch 日志核对扫描丢弃、配准退出和时钟异常。

### RViz2 基础链路

RViz2 使用 `slam_bringup` 安装的独立启动入口和内置 Map、LaserScan、TF 显示项。
先在已有地图的 ROS 图上打开视图，检查 Map 晚加入后仍显示栅格、LaserScan 与地图对齐、
TF 连通。关闭并重新打开 RViz2，检查建图仍在运行。保存栅格和位姿图后，启动 Map Server
重新打开栅格图并核对边界、朝向和尺度。步骤见 [RViz2 看图与保存](../src/slam_bringup/README.md#rviz2-看图与保存)。

开发环境已验证视图配置、默认启动参数、自定义 namespace、话题重映射、固定坐标系和仿真时间。
实际窗口在具有图形会话的 Ubuntu 主机验收。 [保存与重载记录](#依赖安装后复验)

#### 开发机回放样本

开发机曾使用 45 秒的合成房间录包复验，包含 `/map`、`/scan`、`/tf` 和 `/tf_static`。
逐帧解码确认扫描时间戳和动态 TF 匹配、扫描点落在房间墙线上。
使用实际 ROS 2 播放器验证了话题传输，播放开始约 3 秒后才订阅的节点仍收到只发布一次的地图和静态 TF。
另一次回放用 `/clock` 和实际 TF2 缓冲区验证了晚加入后的 5 帧扫描均能按各自时间戳变换到 `map`，
正前方测距与已知墙面位置一致。样本已清理，复验时需自行准备录包并设置 `fixture`。

在装有 RViz2 的开发机上，从加载了工作区的两个终端使用同一个空闲 ROS 域，例如下例的 207。
先启动播放器，再在录包结束前打开 RViz2，检查地图、扫描轮廓和 TF。

```bash
# 终端 A，从 tk27_slam 根目录执行；fixture 指向自行准备的样本目录
export ROS_DOMAIN_ID=207 ROS_LOCALHOST_ONLY=1
fixture=data/bags/room_sample
ros2 bag play "$fixture/room_bag" --clock 100 \
  --qos-profile-overrides-path "$fixture/playback_qos.yaml"

# 终端 B
export ROS_DOMAIN_ID=207 ROS_LOCALHOST_ONLY=1
ros2 launch slam_bringup rviz.launch.py use_sim_time:=true
```

该样本曾包含 `room.yaml`，可用于 Map Server 重新加载验收。`legacy_1104.yaml` 是从旧工程
另存的真实栅格样本，已离线核对像素、分辨率和原点。旧工程共 40 份地图图像完整解码。
`beijing_success1_fixed.pgm` 使用 Photoshop 文件头，读图失败。
这个样本覆盖 RViz2 的地图订阅、scan 和 TF。需要对比真实传感器在两个后端的表现时，使用带
`/livox/lidar` 和 `/livox/imu` 的原始 MID360 录包。

在上述录包播放期间，从同一 ROS 域的另一终端保存栅格图。以下命令为每次测试创建新的保存目录。

```bash
export ROS_DOMAIN_ID=207 ROS_LOCALHOST_ONLY=1
mkdir -p log/validation
save_dir=$(mktemp -d "$PWD/log/validation/rviz-saved.XXXXXX")
ros2 run nav2_map_server map_saver_cli -t /map -f "$save_dir/room_saved" --fmt pgm --mode trinary
ls -l "$save_dir/room_saved.yaml" "$save_dir/room_saved.pgm"
```

播放结束后，用 [Map Server 步骤](../src/slam_bringup/README.md#rviz2-看图与保存) 重新打开保存的 YAML。
静态重载时重新打开使用默认时钟的 RViz2，核对边界、朝向和尺度。复验时需自行准备并复制样本目录。
位姿图归档用实际运行的 SLAM Toolbox 生成。

### 实机、保存与导航

1. 按 [目标机构建命令](setup.md#构建工作区) 重建并核对包路径。根 namespace 下独立启动底盘和 MID360。
   旧综合 `driver.launch.py` 同时发布 scan 和安装 TF，这条 SLAM 链路使用独立驱动入口。
   将该车的 MID360 JSON 放到 `config/local/MID360_config.json`，确认 `config/robot.yaml` 的
   `common.use_sim_time: false`。各终端使用同一 ROS 域，`./tk` 会加载主控的安装环境。[配置准备](setup.md#整车配置)

   ```bash
   # 分别在独立终端运行
   ./tk base
   ./tk lidar
   ./tk slam
   ./tk rviz
   ```

   用实时传感器数据复测安装外参，调整 `robot_mount.yaml` 中的车体盒子覆盖导航姿态下的车体，确认近处障碍仍可见。
   用静止、直行、原地转向和低速闭环检查速度、方向和地图更新。
   用 `./tk status` 查看发布者。手动加载安装环境后，可通过 `ros2 topic info` 的 `--verbose` 输出和 TF 树核对 `/scan`、`/tf` 与 `/tf_static` 的发布者，
   `odom → base_link` 和安装 TF 来自基座适配器，`map → odom` 来自 `slam_toolbox`。
   实机记录使用 `python3 tools/check_slam.py --output log/slam/robot.json`。
2. 在线建图稳定后，保留组合 SLAM，确认整车配置中的 `nav2.mode` 为 `slam`，在另一个终端接入在线导航。

   ```bash
   ./tk nav
   ```

   验证 Nav2 收到 `/odometry`、`/scan`、`/map` 和完整 TF 后通过就绪检查，DWB 生命周期节点
   激活且 `ComputePathToPose` 能生成路径。再执行低速短距离目标，观察到达和停车。
3. 在 SLAM Toolbox 所在主机上，用启动建图进程的用户保存栅格图和位姿图。每次保存用一个新名称。

   ```bash
   ./tk save tinker_loop
   ```

   命令完成后核对 `.yaml`、`.pgm`、`.posegraph`、`.data` 四个文件，再用 RViz2 重载栅格。[RViz2 看图与保存](../src/slam_bringup/README.md#rviz2-看图与保存)
   [Nav2 保存命令](https://github.com/ros-navigation/navigation2/blob/humble/nav2_map_server/src/map_saver/main_cli.cpp) ·
   [SLAM Toolbox 位姿图服务](https://github.com/SteveMacenski/slam_toolbox/blob/humble/srv/SerializePoseGraph.srv)

   验证保存图定位时，停止在线导航、组合 SLAM 和独立 Map Server，保留实时驱动。将 `config/robot.yaml` 的
   `nav2.mode` 设为 `mapped`，`nav2.map` 设为刚保存的栅格图，例如 `../data/maps/tinker_loop.yaml`。
   下面三条命令分别运行在不同终端，前两个组件从同一份配置继承后端、安装及扫描参数。

   ```bash
   ./tk odom
   ./tk scan
   ./tk nav
   ```

   确认 `map_server` 发布保存的地图。在 RViz2 工具栏添加 **2D Pose Estimate**，向 `/initialpose` 设置
   AMCL 初始位姿，再核对 scan 和地图对齐。导航入口会等待定位 TF，必要时设置 `nav2.input_timeout: 120`。
4. 停止 mapped 进程、独立里程计和 scan 入口。用实时数据从已知起始位姿恢复位姿图，
   检查对齐、扩图和另存。 [位姿图续建](#位姿图续建)

### 无图导航与参数检查

在单车根命名空间中，结束在线或有图导航及组合 SLAM，保留独立驱动。将 `config/robot.yaml` 的
`nav2.mode` 设为 `mapless`，删去有图模式的 `nav2.map`。保留已经独立运行的里程计和 scan，或分别在新终端补启动。
自定义话题时用 `nav2.robot_file` 引用对应的机器人配置。使用 RViz2 查看无图导航时将固定坐标系设为 `odom`。

```bash
./tk odom
./tk scan
./tk nav
```

查看 launch 参数和 Nav2 合成结果时可直接运行下面的命令。

```bash
ros2 launch navigation_bringup robot_nav.launch.py --show-args
ros2 launch navigation_bringup navigation.launch.py --show-args
ros2 launch slam_bringup slam.launch.py --show-args
ros2 run navigation_bringup render_config --mode mapless --controller mppi
```

### 本机验证记录

从 `tk27_slam` 根目录加载本机安装并复跑回归。这些测试包含两个后端的输入处理、基座转换、
按时间戳查 TF、车体裁剪、launch 契约、续建恢复和 Map Studio 的 ROS I/O。HTTP 测试在
安装 Python Web 依赖后运行。 [Map Studio 验收顺序](../src/map_studio/README.md#验收顺序)

```bash
source install/setup.bash
export PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 ROS_LOG_DIR="$PWD/log/ros"
python3 -m pytest -q -p no:cacheprovider -c /dev/null \
  src/navigation_bringup/test src/slam_bringup/test src/map_studio/test \
  --ignore=src/map_studio/test/test_server.py --ignore=src/map_studio/test/test_server_edit.py \
  --ignore=src/map_studio/test/test_server_live.py
for package in fast_lio kiss_icp odometry_adapter slam_bringup; do
  ctest --test-dir "build/$package" --output-on-failure
done
```

### 位姿图续建

1. 在原地图覆盖的区域内确定重启后的基座位姿，保存同一轮生成的 `.posegraph` 和 `.data`，
   停止上一轮建图。续建使用与原图一致的扫描坐标系及几何配置。
2. 提供同一几何配置的 MID360 输入，可使用真机传感器或者已知起点的录包。可把 `config/robot.yaml` 复制为
   `config/resume.yaml`，填写 `slam.pose_graph`（如 `../data/maps/tinker_loop`）和 `slam.start_pose`，
   从项目根目录用 `ros2 launch navigation_bringup robot_slam.launch.py config_file:=config/resume.yaml` 续建。
   回放时设 `common.use_sim_time: true` 并播放 `/clock`。核对日志出现 `Restored occupancy grid received`，
   并在 RViz2 中确认出现原地图。
3. 等首帧匹配后检查 `map → base_link` 和机器人在旧图里的朝向与位置。确认对齐后进入新区域，
   检查旧区域仍在、地图能扩展，然后将栅格和位姿图保存到新的文件前缀。
4. 用缺少 `.data` 的文件对重试，检查启动前直接报错。再在隔离域提供一个无法反序列化的文件对，
   确认 scan 不进入建图，launch 最迟在加载超时后以失败状态退出。

隔离 ROS 图验证了无关地图、
已开始扫描的地图及无效栅格无法触发 scan 转发，只有建图节点的有效启动地图会放行。
启用仿真时间且没有 `/clock` 或地图时，扫描转发节点在 60 秒墙钟超时后返回非零。
已在含 `slam_toolbox` 的 Humble 开发环境使用合成扫描完成实际归档、反序列化、scan 放行与另存。
真实数据的对齐和扩图在目标机用实时 MID360 复测，检查重启后的位姿与机器人实际位置一致。

## Map Studio 源码验证

### 开发环境复验

使用前端锁定依赖和本机 Node 24 运行 Vitest、TypeScript 类型检查和 Vite 生产构建。
66 项前端测试通过。新版 `web/dist` 包含续建和起始位姿控件，已验证安装目录中的 HTML、JS 和 CSS
与构建产物一致。构建网页时使用支持当前 Vite 和 Vitest 的 Node 版本。

`map_studio` 当时安装到 `tk27_slam/install/map_studio`。安装 Nav2 消息和 SLAM Toolbox 后，10 项 `test_ros_io.py` 在隔离
ROS 域通过，覆盖地图、TF、速度看门狗和保存服务接口。本机尚缺 FastAPI、Uvicorn 和 httpx。
浏览器和 HTTP 联调见 [Map Studio 验收顺序](../src/map_studio/README.md#验收顺序)。
