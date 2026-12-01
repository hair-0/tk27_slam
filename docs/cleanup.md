# 迁移清理记录

汇总从 `tk26_navigation` 迁入后对算法接口、启动编排和运行产物的清理。算法原文件和校验值按首次迁入记录保留，便于追溯后续修改。[迁移进度与计划](Migration.md) · [项目结构](structure.md) · [环境准备](setup.md)

## FAST-LIO2

2026-10-14 的首轮源码修复集中在 `src/fast_lio` 的输入、输出和资源管理。IKFoM、ikd-Tree 和 `use-ikfom.hpp` 沿用原版。算法包名和可执行文件仍为 `fast_lio` 与 `fastlio_mapping`。[首次迁入记录](FAST_LIO_MIGRATION.md) · [原始校验值](fast_lio_reference_checksums.json)

- **点云读取。** MID360 PointCloud2 使用真实逐点时间，移除按旋转角度估计逐点时间的旧分支。按雷达类型选择输入，类型 1 使用 Livox CustomMsg，类型 4 使用 MID360 PointCloud2。检查消息布局、字段类型、有限数值和扫描时间范围。空线束和 IMU 初始化阶段避免越界及复用旧输出。
- **缓存与时钟。** 点云和时间戳用同一个队列元素保存，锁由作用域管理。`common.max_lidar_buffer` 和 `common.max_imu_buffer` 默认分别限长 20 和 2000。重复时间戳丢弃，队列溢出丢弃最旧待处理数据并报告。时间倒退时停止算法并报告，重新开始或循环回放需重启里程计链路。修正秒到 ROS 纳秒的转换。
- **里程计。** 发布前按实际滤波状态索引填入当前帧的协方差。填写 IMU 子坐标系下的线速度、扣除陀螺偏置的角速度及其协方差，保留交叉项。
- **内存与输出。** 修复匹配点云清空后继续下标写入的问题，将固定残差和选择数组改为按当前帧大小分配。移除大型计时数组，可选运行日志按帧写入。`publish.path_history_limit` 默认最多保留 2000 个轨迹位姿。
- **构建与参数。** 统一 C++17，显式链接 OpenMP 和线程库，增加输入缓存、外参和输出路径的参数检查，清理未使用的 Python 开发库依赖和 `ROOT_DIR` 编译定义。保留 Livox CustomMsg 编译接口，由独立的 `livox_ros_driver2` 提供。[独立 Livox 工作区](setup.md#独立-livox-工作区)

`src/fast_lio/config/mid360.yaml` 与标准入口的 `src/slam_bringup/config/fast_lio.yaml` 均消费原始雷达和 IMU 输入，根命名空间下为 `/livox/lidar` 和 `/livox/imu`。PointCloud2 布局须保留以下字段，读取支持未对齐字段、大小端及组织点云的行间填充。

| 字段 | 类型 |
| --- | --- |
| `x`、`y`、`z`、`intensity`（也接受 `reflectivity`） | FLOAT32 |
| `tag`、`line` | UINT8 |
| `timestamp` | FLOAT64 |

旧工程的 Livox 驱动发布绝对纳秒逐点时间。MID360 基线使用 `preprocess.lidar_type: 4`、`timestamp_unit: 3`、`timestamp_is_absolute: true` 和 `max_scan_duration: 1.0`。单位编号沿用 0 秒、1 毫秒、2 微秒、3 纳秒。换数据源时按实际消息设置单位和绝对或相对标志。逐点偏移转换为毫秒供去畸变使用，整帧时长在抽点前计算。旧 `/livox_cloud_filtered` 会丢失必要字段，标准入口应接原始点云。

运行时输出由 `output_directory` 指定，默认 `./fast_lio_output` 相对于进程工作目录。`runtime_pos_log_enable: true` 时日志写入 `Log` 子目录。相对 `map_file_path` 在输出目录下解析，绝对路径按给定位置保存。空地图、目录创建失败和写入失败会通过服务响应或日志报告。

标准入口把原生里程计和当前帧点云分别映射至 `fast_lio/odometry` 和 `fast_lio/cloud_registered_body`，关闭算法 TF 和在线外参估计，由基座适配器按固定安装关系发布基座输出。独立算法入口的参数仍以调用者所加载的 YAML 为准。[SLAM 运行接口](../src/slam_bringup/README.md)

## KISS-ICP

2026-10-14 迁入 ROS 2 wrapper 和 C++ core 后，审查了输入输出、去畸变、配准、体素局部地图、阈值更新及构建。[来源和校验值](KISS_ICP_MIGRATION.md)

- **输入。** 检查布局、字段类型、行间填充、大小端及有限数值，使用 `memcpy` 读取可能未对齐的 Livox 时间戳。过滤无效几何和不可信 `tag` 时保持点与时间配对。
- **去畸变与时钟。** 去畸变要求有效逐点时间，拒绝空扫描、零跨度、错单位及超出扫描时间范围的扫描。支持 `timestamp`、`time` 或 `t` 字段及 FLOAT64、FLOAT32、UINT32。Livox 基线使用绝对纳秒，去畸变点云和里程计都使用扫描中点时间。重复消息跳过，扫描时间倒退在更新 ICP 局部地图前退出。
- **里程计。** 用相邻位姿的 SE(3) 增量除以时间间隔计算机体速度。首帧给出较大的速度协方差，后续速度和位姿协方差使用可配置的启发值。需要安装 TF 的配置在查询失败时停止处理，不用单位变换顶替。统一入口保留传感器原生位姿，由适配器处理基座转换。
- **配准与资源。** ICP 检出少于六个对应点、线性系统退化或非有限增量时报错退出。保留原配准残差、雅可比、鲁棒核、去畸变和局部地图公式。当前帧点云独立启用，关键点和局部地图诊断默认关闭，关闭时跳过局部地图副本。
- **构建。** ROS 包直接使用随包 C++ core，依赖系统的 Eigen3、Sophus、TBB 和 tsl-robin-map。原第三方脚本作为来源留档，正常构建无需另外下载算法或依赖。[系统依赖](setup.md#ubuntu-2204-系统依赖)

当前 `src/slam_bringup/config/kiss_icp.yaml` 使用 0.5 m 最小距离、0.2 m 体素和启用去畸变，旧配置为 5 m、1 m 和关闭去畸变。现行值用于统一输入下的对比，实车定值待验证。标准入口让 `/scan` 消费完整去畸变当前帧，体素关键点用于配准。[双后端回放](VALIDATION.md#两套后端回放)

## SLAM 编排与坐标系

- **输入和发布者。** 独立 MID360 入口提供原始雷达与 IMU，组合建图选择一个里程计后端。原生里程计保留传感器 child frame，适配器按安装外参变换位姿、速度和协方差，发布 `/odometry` 和唯一的 `odom → base_link`。标准入口从同一标定生成基座到传感器的 TF。
- **scan 与时钟。** 车体裁剪将去畸变点云按消息时间戳变换到基座，检查有效布局并丢弃缺 TF 或无有效点的帧。组合入口校验算法点云输出、SLAM 坐标系和 scan 话题与安装配置是否一致。实车和回放分别使用实时时钟和 `/clock`，里程计、建图与可视化采用同一时钟。
- **建图与续建。** 在线 SLAM 由 SLAM Toolbox 发布 `map → odom`，有图定位由 AMCL 发布。恢复位姿图时先检查归档文件对，收到恢复栅格后再放行扫描。损坏归档、等待超时和关键进程异常退出由 launch 结束当前链路并报告错误。
- **启动参数。** `profile.launch.py` 默认从 `config/robot.yaml` 读取各组件配置。里程计和 scan 可以独立启动并沿用同一份标定。文件路径相对于 YAML 所在目录解析，整车 Nav2 入口使用外部基座里程计。[启动关系](structure.md#启动与运行关系) · [整车配置](setup.md#整车配置)

## Nav2 配置与启动

- **配置。** 公共和模式参数分离，各模式共用机器人 footprint、时钟和 frame 定义。控制器以旧 DWB 配置和旧 MPPI 的 `FollowPath` 为基线，跟随采用旧 DWB 中的 `Tracking` 与 `TrackingCruise`。参数合成验证 MPPI 周期以及行为树引用的控制器和 goal checker，实车控制参数在板端联调确认。
- **指令与地图。** 控制器和恢复行为的速度指令都经过速度平滑器。无图模式使用滚动代价地图并省略静态地图层。启动时显式向 Humble 的 `RemovePassedGoals` 提供坐标系。清理未生效的 EKF 键 `kissicp` 与 `kissicp_config`，由外部里程计模式接入雷达里程计。[Nav2 Humble 的 RemovePassedGoals](https://github.com/ros-navigation/navigation2/blob/humble/nav2_behavior_tree/plugins/action/remove_passed_goals_action.cpp)
- **进程。** 使用一套独立进程启动图，按输入、生命周期节点就绪顺序启动。等待按单调墙钟计时，仿真时钟暂停时仍能超时退出。主控联调记录 CPU 和通信开销，用于评估组合进程的收益。

## 生成产物与路径

| 路径 | 清理时怎么处理 |
| --- | --- |
| `build/`、`install/` | 属于本机 colcon 产物。需要全量重建时清理，重新构建后再运行 `./tk`。 |
| `log/`、Python 和测试缓存 | 先保留仍需排查的日志与报告，再清理已用完的产物。 |
| `src/map_studio/web/node_modules/`、`src/map_studio/web/dist/` | 可从锁定的依赖重新生成。需要网页时先执行前端构建，再由 colcon 安装。 |
| `config/local/`、`config/replay.yaml`、`config/resume.yaml`、`data/maps/`、`data/bags/` | Git 默认忽略。实车标定、现场配置、地图、位姿图和录包按车保留。 |
| `fast_lio_output/` | 默认的本地算法输出目录。Git 默认忽略，含需复查的点云或运行日志时先归档。 |

清理按具体路径进行。运行中的主控需要 `install/`，独立的 Livox 安装也由其工作区单独管理。迁移主控时携带源码和现场配置与数据，在目标机重新构建。[构建准备](setup.md#构建工作区) · [开发机复验记录](VALIDATION.md#上车前开发机复验)

## 构建和验证记录

Ubuntu 22.04 / ROS 2 Humble 开发环境已构建独立 Livox 驱动、SDK2 和两个里程计包。从构建后的 `tk27_slam` 根目录可以核对产物及回归测试。

```bash
source install/setup.bash
ros2 pkg prefix fast_lio
ros2 pkg executables fast_lio
ros2 pkg prefix kiss_icp
ros2 pkg executables kiss_icp
ctest --test-dir build/fast_lio --output-on-failure
ctest --test-dir build/kiss_icp --output-on-failure
```

`fastlio_mapping` 和 `kiss_icp_node` 分别来自本工作区 `install/fast_lio` 和 `install/kiss_icp`。`fast_lio_runtime_test` 与 `kiss_input_test` 通过。组合入口用合成点云及 IMU 验证了基座里程计、scan 与对应时间的 TF、栅格图保存重载和位姿图续建。[FAST-LIO 复验](VALIDATION.md#fast-lio-构建与启动复验) · [KISS-ICP 验证](KISS_ICP_MIGRATION.md#验证边界)

实车待核对 MID360 去畸变、标定、运行延迟、ICP 退化和地图质量，FAST-LIO2 的其他雷达分支仍待运行验收。需要重复比较时可录制同一路段的原始话题，用相同几何配置及速率回放。[实机与导航](VALIDATION.md#实机保存与导航) · [输入回放](VALIDATION.md#两套后端回放)
