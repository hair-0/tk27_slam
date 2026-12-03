# 环境准备与部署

从源码准备一台 Ubuntu 22.04 / ROS 2 Humble 主机时，按「系统依赖 → Livox → 可选网页打包 → 工作区构建 → 实车配置」执行。下面用 Bash，除注明的步骤外都从 `tk27_slam` 根目录运行。日常启动命令见 [README](../README.md)。

## Ubuntu 22.04 系统依赖

在已配置 ROS 2 Humble APT 软件源的 Ubuntu 22.04 主机上安装 ROS 基础环境、构建工具和运行包。

```bash
sudo apt update
sudo apt install build-essential cmake git python3-colcon-common-extensions python3-pytest \
  libapr1-dev libeigen3-dev libtbb-dev robin-map-dev \
  ros-humble-ros-base ros-humble-ament-cmake-pytest \
  ros-humble-pcl-ros ros-humble-pcl-conversions ros-humble-sophus \
  ros-humble-slam-toolbox ros-humble-pointcloud-to-laserscan ros-humble-rviz2 \
  ros-humble-navigation2 ros-humble-robot-localization ros-humble-rosbag2
```

## 获取源码

在计划存放项目的目录执行。SSH 克隆使用终端已配置的 GitHub 密钥。

```bash
git clone git@github.com:hair-0/tk27_slam.git
cd tk27_slam
```

示例使用同级的 `livox_ws`。主控和开发机各自从源码生成 `build/`、`install/` 和 `log/`。部署时带上源码、实车配置和需要的地图。

## 独立 Livox 工作区

Humble 版 `livox_ros_driver2` 提供 MID360 驱动以及 FAST-LIO2 构建用的消息接口。若主控已有可用安装，可直接构建工作区并将 `livox_install` 指向它的实际安装前缀。[构建工作区](#构建工作区)

### 准备 Livox 源码

首次构建可使用已验证的旧版驱动提交和锁定的 Livox SDK2。命令从 `tk27_slam` 根目录执行，将 `legacy_repo` 设为包含指定提交的 `tk26_navigation` 仓库路径。离线部署时提前将驱动和 SDK2 的对应源码分别放到 `livox_ws/src/livox_ros_driver2` 和 `livox_ws/vendor/Livox-SDK2`，然后直接构建。

```bash
legacy_repo="$(realpath ../tk26_navigation)"
livox_ws="$(realpath -m ../livox_ws)"
mkdir -p "$livox_ws/vendor"
git -C "$legacy_repo" archive f82e397b0fb7ea2e3b179b95e9488fb0f452d04b src/livox_ros_driver2 \
  | tar -xf - -C "$livox_ws"

sdk_src="$livox_ws/vendor/Livox-SDK2"
git init "$sdk_src"
git -C "$sdk_src" fetch --depth 1 https://github.com/Livox-SDK/Livox-SDK2.git \
  f5d9375f84efe2b15bc0a052d3e18482ed13adf4
git -C "$sdk_src" checkout --detach FETCH_HEAD
```

### 构建 Livox SDK2 和驱动

SDK2 和驱动安装到同一个前缀。驱动的环境钩子将该前缀的 `lib` 目录加入动态库搜索路径。

```bash
(
  cd ../livox_ws || exit
  source /opt/ros/humble/setup.bash

  cmake -S vendor/Livox-SDK2 -B build/livox_sdk2 \
    -DCMAKE_BUILD_TYPE=Release "-DCMAKE_INSTALL_PREFIX=$PWD/install"
  cmake --build build/livox_sdk2 --parallel 2
  cmake --install build/livox_sdk2

  colcon build --base-paths src --merge-install --packages-select livox_ros_driver2 \
    --cmake-args -DROS_EDITION=ROS2 -DHUMBLE_ROS=humble -DBUILD_TESTING=OFF \
    "-DLIVOX_LIDAR_SDK_LIBRARY=$PWD/install/lib/liblivox_lidar_sdk_shared.so" \
    "-DLIVOX_LIDAR_SDK_INCLUDE_DIR=$PWD/install/include"

  source install/local_setup.bash
  ros2 pkg prefix livox_ros_driver2
  ros2 interface show livox_ros_driver2/msg/CustomMsg
  ldd install/lib/liblivox_ros_driver2.so | grep liblivox_lidar_sdk_shared
)
```

确认包前缀和 SDK2 共享库都指向本机 `livox_ws/install`。

## 构建工作区

需要 Map Studio 时，先打包网页。在干净的 Bash 终端加载系统 Humble 和本机 Livox 安装。若 Livox 工作区在其他位置，将 `livox_install` 改为实际安装路径。[网页打包](#打包网页)

```bash
source /opt/ros/humble/setup.bash
livox_install="$(realpath ../livox_ws/install)"
source "$livox_install/local_setup.bash"
ros2 pkg prefix livox_ros_driver2
colcon build --base-paths src
```

内存有限时，可用下面的命令代替并行构建。

```bash
MAKEFLAGS=-j2 colcon build --base-paths src --executor sequential
```

## 加载运行环境

在每个新的 Bash 终端，从项目根目录加载安装环境，再运行 README 的原生 ROS 命令。安装环境会设置 `TK27_SLAM_ROOT`，默认将 ROS 日志放在 `log/ros/`。

```bash
source install/setup.bash
printf '%s\n' "$TK27_SLAM_ROOT"
```

底盘入口是 `ros2 launch tracer_base tracer_mini_base.launch.py`。若构建项目时已加载底盘工作区，它会随项目环境加载。底盘装在单独工作区时，在启动底盘或运行 Map Studio 实车任务的终端加载实际的底盘驱动环境，例如 `source /path/to/tracer_ws/install/setup.bash`。

`./tk` 保留为现场快捷命令。构建后，它自动加载项目安装环境并沿用当前 ROS 域，也可以从其他目录用脚本的绝对路径运行。构建前仍可查看帮助。

```bash
./tk help
```

多终端使用同一个 `ROS_DOMAIN_ID`。在另一台机器上打开 RViz2 时，使用同一 ROS 域，并确保两台主机上的 `ROS_LOCALHOST_ONLY` 均为 `0` 或未设置。

按 README 的顺序在独立终端启动各进程。每个进程在前台运行，在相应终端按 Ctrl-C 停止。地图、scan 与 TF 对齐后接入 Nav2。`./tk status` 在短暂发现窗口后显示 `/livox/lidar`、`/livox/imu`、`/odometry`、`/scan` 和 `/map` 的发布者数量，并在控制器响应时显示 `/controller_server` 的生命周期状态。[实车命令](../README.md#by-hand)

首次构建后核对包来源。Livox 指向独立工作区，SLAM 和导航启动包指向本机 `tk27_slam/install`，Nav2 指向本机 Humble 的安装前缀。

```bash
ros2 pkg prefix livox_ros_driver2
ros2 pkg prefix fast_lio
ros2 pkg prefix kiss_icp
ros2 pkg prefix slam_bringup
ros2 pkg prefix navigation_bringup
ros2 pkg prefix nav2_controller
```

## 整车配置

### 连接底盘与 MID360

给实车加载独立底盘驱动。Tracer Mini 使用 CAN 接口，先查看接口状态。若需要手动启用 `can0`，请按该车设定配置比特率。下列启用命令沿用旧版 Tinker 的 `500000` 基线，适用于确认使用该速率且接口尚未启用的车辆。

```bash
ip -details link show can0
ros2 pkg prefix tracer_base
```

```bash
sudo ip link set can0 up type can bitrate 500000
```

为 MID360 准备该车对应的 JSON，核对传感器和主控的网络地址。图形终端使用可运行 RViz2 的桌面会话。

### 填写 robot.yaml

项目根目录已包含 `config/robot.yaml`。在根目录执行，把源文件替换成该车实际的 MID360 JSON。该 JSON 与其他实车校准文件放在 Git 忽略的 `config/local/`。编辑整车配置里的路径时，以配置文件所在目录为基准。

```bash
mkdir -p config/local data/maps data/bags
cp -n /path/to/your/MID360_config.json config/local/MID360_config.json
"${EDITOR:-nano}" config/robot.yaml
```

| 字段 | 设置 |
| --- | --- |
| `common.use_sim_time` | 实车设为 `false`。录包回放可复制为 `config/replay.yaml` 并设为 `true`，由播放器提供 `/clock`。 |
| `common.namespace` | 单车共用入口使用空字符串，表示根命名空间。 |
| `mid360.config_path` | 默认 `local/MID360_config.json`。 |
| `slam.backend` | 默认 `fast_lio`，也可设成 `kiss_icp`。切换后重启 SLAM。 |
| `slam.mount_file` | 随包 `robot_mount.yaml` 可作为模板。将校准文件放在 `config/local/` 后，可用 `local/robot_mount.yaml` 引用。 |
| `slam.odometry_params_file`、`slam.scan_params_file`、`slam.slam_params_file` | 需要覆盖时引用对应算法、LaserScan 或 SLAM Toolbox 的 YAML。省略时用所选后端和模块的随包参数。 |
| `nav2.mode`、`nav2.map` | 默认 `slam`。有图定位设为 `mapped` 并指定 `../data/maps/site.yaml` 这样的栅格图。使用 `slam` 或 `mapless` 时移除 `nav2.map`。 |
| `nav2.robot_file`、`nav2.controller` | 机器人话题、坐标系和 footprint 与实车保持一致。控制器默认 `dwb`，也可设成 `mppi`。 |

在建图主机上，用启动 SLAM Toolbox 的用户执行 `./tk save`。Map Studio 与 `./tk save` 默认使用 `data/maps/`，也可通过 `MAP_STUDIO_MAPS_DIR` 指向已有目录。用 `./tk record` 把原始点云和 IMU 录制到 `data/bags/`。两个命令都可指定新名称，例如 `site_1`，省略时使用时间戳。遇到同名归档时会提示改用新名称。

需要单独回放或续建时，将配置复制为同目录的 `config/replay.yaml` 或 `config/resume.yaml`，从项目根目录运行 `ros2 launch navigation_bringup robot_slam.launch.py config_file:=config/replay.yaml`，续建时把文件名换成 `config/resume.yaml`。同目录复制可保留 `local/` 与 `../data/maps/` 引用。[录包回放](VALIDATION.md#两套后端回放) · [位姿图续建](VALIDATION.md#位姿图续建)

[整车配置](../config/robot.yaml) · [安装外参与坐标系](../src/slam_bringup/README.md#安装配置与-tf)

### 可选迁移以前的本机文件

仅在使用过旧目录的机器上执行。以下命令从项目根目录运行，导入已有的配置和归档。旧启动 YAML 复制后可用作核对，选取需要的车载配置合并到 `config/robot.yaml`。地图和录包只导入空目录，已有归档时按不同前缀手动导入整套文件。

```bash
legacy_config="$HOME/.config/tk27_slam"
legacy_data="$HOME/.local/share/tk27_slam"
mkdir -p config/local data/maps data/bags

if [[ -f "$legacy_config/robot.yaml" ]]; then
  cp -n "$legacy_config/robot.yaml" config/local/robot.previous.yaml
fi
if [[ -f "$legacy_config/MID360_config.json" ]]; then
  cp -n "$legacy_config/MID360_config.json" config/local/MID360_config.json
fi
if [[ -d "$legacy_data/maps" ]] && [[ -z "$(find data/maps -mindepth 1 -print -quit)" ]]; then
  cp -a "$legacy_data/maps/." data/maps/
fi
if [[ -d "$legacy_data/bags" ]] && [[ -z "$(find data/bags -mindepth 1 -print -quit)" ]]; then
  cp -a "$legacy_data/bags/." data/bags/
fi
```

旧配置引用其他 JSON 或标定文件时，将需要的文件复制到 `config/local/`，再更新相对引用。地图迁移保留栅格 YAML 与图片、位姿图与 `.data` 的相对位置。如果旧地图的 `image` 使用绝对路径，编辑复制后的 YAML 指向已复制的图片。录包保留其目录、`metadata.yaml` 与数据文件。需要 Map Studio 时按下方步骤创建本机虚拟环境。

## Map Studio

需要浏览器地图工具时，准备网页和 Python 服务依赖。实车通过 Map Studio 启动建图或定位时，还需要可以使用的 `can0`、底盘驱动安装和 MID360 JSON。

### 打包网页

使用 Node 20 或更新版本和 npm。从 `tk27_slam` 根目录运行，然后进行工作区构建。

```bash
node --version
npm --version
(
  cd src/map_studio/web || exit
  npm ci
  npm run build
)
```

如果已经构建过工作区，打包后在加载了 Humble 和 Livox 的构建终端重新安装 Map Studio 包。

```bash
colcon build --base-paths src --packages-select map_studio
```

### 安装 Python Web 依赖

使用与 Humble 的 `rclpy` 匹配的系统 Python。创建保留系统包访问权限的虚拟环境，并安装项目锁定的依赖。

```bash
sudo apt install python3-venv
python3 -m venv --system-site-packages .venv/map-studio
.venv/map-studio/bin/python -m pip install -r src/map_studio/requirements.txt
```

用 `ros2 run map_studio server` 启动服务。它使用项目内的虚拟环境、`config/robot.yaml` 和 `data/maps/`。仅浏览、编辑地图和标点时加 `--no-ros`。快捷命令 `./tk studio` 和 `./tk poses` 仍可使用。

需要覆盖默认设置时，使用 `MAP_STUDIO_PYTHON` 选择解释器，用 `--robot-config` 选择整车配置，或用 `--mid360-config` 覆盖雷达 JSON。仿真可通过 `TINKER_SIM_ROOT` 或 `sim_base.launch.py` 的 `project_root` 指向 tinker-sim 源码。

[Map Studio 使用命令](../src/map_studio/README.md#安装与运行) · [主控验收计划](Migration.md#上车前与实车验收计划)
