# FAST-LIO2 首轮源码清理

2026-10-14，仅修改 `tk27_slam/src/fast_lio`。旧工程未修改；
IKFoM、ikd-Tree 和 `use-ikfom.hpp` 保持原文件内容。
本轮修复输入、输出及资源管理中的具体缺陷，尚未完成整个算法的模块化重构。
初次迁移的来源与校验值保留在 [FAST_LIO_MIGRATION.md](FAST_LIO_MIGRATION.md)
及原校验记录中，原校验值不覆盖为清理后的文件值。

## 已修改的行为

- MID360 PointCloud2 使用真实逐点时间戳，移除基于旋转角度推算时间的旧分支。
  恢复不同雷达类型的分支选择；类型 1 订阅 Livox CustomMsg，类型 4 订阅
  MID360 PointCloud2。检查消息布局、字段类型、有限数值和扫描时间范围。
- 将点云与时间戳存为同一个队列元素，给雷达和 IMU 队列设置容量上限，
  使用自动释放的锁。重复时间戳丢弃，容量溢出丢弃最旧待处理数据并报告。
- 时间戳倒退时停止算法并报告错误，需重启节点；不沿用旧滤波器和地图状态
  处理新的时间域。rosbag 循环播放也应配合重启。修正秒到 ROS 纳秒时间的转换。
- 里程计先填写当前帧协方差再发布，按照实际状态索引提取协方差。
  填写 IMU 子坐标系中的线速度、扣除陀螺偏置的角速度及其协方差，保留交叉项。
- 修复匹配点云清空后继续下标写入的问题，移除固定长度的残差/选择数组，
  改为按当前帧大小分配。预处理空线束和 IMU 初始化阶段避免越界或复用旧输出。
- 移除大型固定计时数组；可选日志按帧写入文件。轨迹历史有长度上限。
  日志和 PCD 输出不再依赖编译时源码目录，保存失败通过服务响应或日志报告。
- 增加预处理、缓存、外参和输出路径的参数检查；删除未使用的 Python 开发库
  依赖及 `ROOT_DIR` 编译定义。

## MID360 输入约定

默认配置 `config/mid360.yaml` 改为读取原始 `/livox/lidar` 和 `/livox/imu`。
用于里程计的点云必须保留 `x/y/z`、`intensity`（也接受 `reflectivity`）、
`tag`、`line` 和 `timestamp`；坐标与强度为 FLOAT32，tag/line 为 UINT8，
timestamp 为 FLOAT64。读取支持字段未对齐、大小端及组织点云的行间填充。

当前旧工程中的 Livox 驱动提供绝对纳秒逐点时间，因此默认：

```yaml
preprocess:
  lidar_type: 4
  timestamp_unit: 3
  timestamp_is_absolute: true
  max_scan_duration: 1.0
```

时间单位编号沿用原包：0 秒、1 毫秒、2 微秒、3 纳秒。
其他数据源必须按实际消息设置单位和绝对/相对时间标志。逐点偏移转换为毫秒
供原去畸变流程使用，整帧时长在抽点前计算，避免抽点改变扫描结束时间。
旧的 `/livox_cloud_filtered` 过滤链会丢失必要字段，不能直接用于此默认输入。

## 运行参数及接口边界

- `common.max_lidar_buffer: 20`、`common.max_imu_buffer: 2000`：待处理输入的容量。
- `publish.path_history_limit: 2000`：发布轨迹最多保留的位姿数。
- `output_directory: ./fast_lio_output`：相对当前进程工作目录的运行输出目录。
  日志仅在 `runtime_pos_log_enable: true` 时打开，写入其 `Log` 子目录。
- 相对 `map_file_path` 在 `output_directory` 下解析；绝对路径按给定位置保存。
  空地图及创建目录/写文件失败会明确报告。

算法原生里程计表示积分得到的 IMU 位姿。标准入口将部分绝对话题映射到相对的 `fast_lio/` 话题，
从机器人安装配置读取 frame ID，将 `publish.tf_en` 设为 `false`，并启动 `odometry_adapter`。
适配器按实际安装外参转换位姿、速度及协方差，发布 `/odometry` 和 `odom → base_link`。
安装外参由机器人配置提供，和算法内部在线估计的雷达与 IMU 外参各自生效。
Livox CustomMsg 的编译依赖仍由外部 `livox_ros_driver2` 提供。

## 构建和验证记录

Ubuntu 22.04 / ROS 2 Humble 开发环境已构建 FAST-LIO、Livox 驱动和 SDK2。完整工作区采用
根目录下的 `build/`、`install/` 和 `log/`。从已经构建的 `tk27_slam` 根目录核对产物和运行回归。
[完整构建](../README.md#构建)

```bash
source install/setup.bash
ros2 pkg prefix fast_lio
ros2 pkg executables fast_lio
ctest --test-dir build/fast_lio --output-on-failure
```

`fastlio_mapping` 来自 `tk27_slam/install/fast_lio`，`fast_lio_runtime_test` 通过。
标准组合入口已用合成点云和 IMU 验证基座里程计、scan、TF、栅格图、地图保存与位姿图续建。
目标机使用独立 MID360 的实时 `/livox/lidar` 和 `/livox/imu` 核对去畸变、外参、延迟和地图质量。
需要重复比较时，可录制同一路段并将原始话题分别回放给两套后端。其他雷达分支的运行验收待进行。
[FAST-LIO 复验](VALIDATION.md#fast-lio-构建与启动复验) · [实机与导航](VALIDATION.md#实机保存与导航)

## 独立 Livox 工作区

已有独立的 Humble 版 `livox_ros_driver2` 时，使用主控上的实际安装前缀。
首次准备时，可以从旧工程的固定提交提取已验证的驱动源码，并获取锁定的 SDK2。
下面从计划放置两个工作区的父目录执行，将 `legacy_repo` 设为源码存档所在位置。
离线部署时提前准备 `livox_ws/src/livox_ros_driver2` 和 `livox_ws/vendor/Livox-SDK2` 源码。
[SDK2 固定提交](https://github.com/Livox-SDK/Livox-SDK2/commit/f5d9375f84efe2b15bc0a052d3e18482ed13adf4)

```bash
legacy_repo="$PWD/tk26_navigation"
livox_ws="$PWD/livox_ws"
mkdir -p "$livox_ws/vendor"
git -C "$legacy_repo" archive f82e397b0fb7ea2e3b179b95e9488fb0f452d04b src/livox_ros_driver2 \
  | tar -xf - -C "$livox_ws"

sdk_src="$livox_ws/vendor/Livox-SDK2"
git init "$sdk_src"
git -C "$sdk_src" fetch --depth 1 https://github.com/Livox-SDK/Livox-SDK2.git \
  f5d9375f84efe2b15bc0a052d3e18482ed13adf4
git -C "$sdk_src" checkout --detach FETCH_HEAD
```

从 `livox_ws` 根目录构建。SDK2 与驱动共用一个安装前缀，驱动的环境钩子负责加入
`install/lib`。Livox 的 CMake 构建需要 PCL 和 APR。 [Ubuntu 22.04 系统依赖](VALIDATION.md#ubuntu-2204-系统依赖)

```bash
cd "$livox_ws"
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
```

确认包前缀是本机 `livox_ws/install`，共享库解析到同一前缀的 `lib`，再构建
`tk27_slam`。 [导航工作区构建](../README.md#构建)
