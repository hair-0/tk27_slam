# FAST-LIO 算法包迁移

> 本文记录 2026-10-13 的初次迁移状态。2026-10-14 已继续修改输入预处理、
> 里程计输出和运行资源管理；当前行为及验证边界见
> [FAST_LIO_CLEANUP.md](FAST_LIO_CLEANUP.md)。下文的源码一致性、Python 依赖、
> ROOT_DIR 输出路径和旧输入话题均属于初次迁移记录，不代表当前实现。
> Ubuntu 22.04 / Humble 开发环境已构建独立 Livox 驱动和 FAST-LIO，用合成点云和 IMU 验证了建图、保存与续建。
> 在目标机使用独立 MID360 驱动的实时数据复验。原始录包可用于同一输入的后端对比。
> [当前构建与验证](FAST_LIO_CLEANUP.md#构建和验证记录) · [实机验收步骤](VALIDATION.md#实机保存与导航)

## 本轮范围

2026-10-13，将旧 `tk26_navigation/src/FAST_LIO_ROS2` 的完整算法包
迁入 `tk27_slam/src/fast_lio`，保留 ROS 包名 `fast_lio` 和可执行文件
`fastlio_mapping`。算法独立于 `slam_bringup` 与导航包。

算法源码、头文件、IKFoM、ikd-Tree、Pose6D 消息、五种雷达配置、旧 launch、
RViz 配置、原 README 和许可证全部保留。只修整 CMakeLists.txt 和 package.xml，
另补 Log/PCD 运行目录。来源及逐文件校验值见
[fast_lio_reference_checksums.json](fast_lio_reference_checksums.json)。

来源仓库 HEAD：`f82e397b0fb7ea2e3b179b95e9488fb0f452d04b`。
算法目录最近一次提交：`b6b6989d928dd00b0ae8cd53fd21cce7d7f9f4dd`。
这些是来源记录，不是新包已通过实机验收的证明。

## 构建依赖

- ROS 2 Humble 的 ament、rclcpp、消息生成、tf2_ros、PCL ROS 接口和消息包。
- Eigen3、PCL、OpenMP、pthread、Python 3 开发库。
- **livox_ros_driver2**：源码仍编译 CustomMsg 接口，因此必须提供该包；
  当前使用 PointCloud2 不代表可以删除此编译依赖。

`livox_ros_driver2` 由独立驱动工作区提供。按当前流程先加载驱动，再从新源码编译。构建后
用 `ros2 pkg prefix fast_lio` 核对包来自本机 `tk27_slam/install/fast_lio`。
[独立 Livox 工作区](FAST_LIO_CLEANUP.md#独立-livox-工作区) · [标准构建](../README.md#构建)

## 构建声明变化

- 统一 C++17，移除重复及冲突的全局 `-std` 参数。
- 保留默认 Release、原 `-O3`/异常支持和 CPU 分线程数规则。
- OpenMP 改为必需并显式链接，匹配源码无条件调用 `omp_get_wtime()` 的事实。
- 通过 `Threads::Threads` 提供 pthread，通过 `Python3::Python` 保留原 Python.h 支持。
- 补齐 tf2_ros、std_srvs、visualization_msgs 及旧 launch 的运行依赖。
- 移除未使用的 matplotlib 查找和 rclcpp_components，使用 Humble 消息 typesupport API。
- 将最低 CMake 版本设为 3.16，以使用上述依赖查找；本迁移目标是 ROS 2 Humble。
- 安装原 README 和 LICENSE；保留原作者、维护者与许可证文件。

原包的 `package.xml` 写 BSD，随包 LICENSE 是 GPL v2 文本，部分源码有自己的
版权说明。本轮保留这些原始声明并记录既有不一致，未替作者重新判定许可证。

## 运行路径与边界

现有算法使用编译时 `ROOT_DIR` 指向源码目录，在其中写 Log/PCD。
本轮提供两个目录及忽略规则，避免默认日志打开时因目录缺失失败。
运行时应保留可写的新源码目录；输出路径参数化留到后续接口修整。

旧算法自带入口保留：

```bash
ros2 launch fast_lio mapping.launch.py rviz:=false
```

它启动算法，不启动雷达、点云过滤、slam_toolbox 或基座静态 TF。
默认配置仍消费 `/livox_cloud_filtered` 与 `/livox/imu`，发布
`/odometry` 和 `odom → lidar_odom_base`。这些是旧基线，当前不作为最终统一接口。
原入口的 `rviz` 默认值仍为 true，示例显式关闭。

本轮未改点云字段、时间补偿、TF、速度/协方差输出或雷达参数。
旧输入过滤与预处理分支的已知问题留待下一阶段逐项修复；保留基线用于比较。
新的 `slam_bringup/odometry.launch.py` 和统一里程计配置也属于下一步。

## 验证记录

Windows 上检查包 XML、所有 YAML 与 Python launch 语法、资源路径及逐文件 SHA-256。
源包 38 个文件中，只修改 CMakeLists.txt/package.xml，其余 36 个文件与旧包字节一致。
额外添加的 Log/PCD `.gitignore` 用于保留目录并忽略运行产物。

初次迁移使用的 Windows 环境没有 ROS 2/colcon，当时只完成静态校验。
后续验证和最新构建入口见 [FAST-LIO 构建和验证记录](FAST_LIO_CLEANUP.md#构建和验证记录)。
