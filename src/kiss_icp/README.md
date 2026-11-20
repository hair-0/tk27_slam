# KISS-ICP ROS 2 Wrapper

在 `tk27_slam` 中，用 `ros2 launch slam_bringup odometry.launch.py backend:=kiss_icp` 启动里程计，
用 `ros2 launch slam_bringup slam.launch.py backend:=kiss_icp` 启动组合建图。
构建使用随包 C++ core 和系统 Eigen3、Sophus、TBB、tsl-robin-map。
Ubuntu 22.04 / ROS 2 Humble 开发环境已通过构建、点云输入 CTest、合成建图和位姿图续建。
目标机用 MID360 实时点云复测，录包可用于和 FAST-LIO 做同一输入的离线对比。
[当前构建与验证](../../docs/KISS_ICP_MIGRATION.md#验证边界) · [实机验收](../../docs/VALIDATION.md#实机保存与导航)

## 来源说明

下文记录原 ROS 2 wrapper 的操作方式，可用于核对迁移来源。

### How to build

You should not need any extra dependency, just clone and build:

```sh
git clone https://github.com/PRBonn/kiss-icp
colcon build
source ./install/setup.bash
```

### How to run

The only required argument to provide is the **topic name** so KISS-ICP knows which PointCloud2 to process:

```sh
ros2 launch kiss_icp odometry.launch.py bagfile:=<path_to_rosbag> topic:=<topic_name>
```

You can optionally launch the node with any bagfile, and play the bagfiles on a different shell:

```sh
ros2 launch kiss_icp odometry.launch.py topic:=<topic_name>
```

and then,

```sh
ros2 bag play <path>*.bag
```

## Out of source builds

Good news! If you don't have git or you don't need to change the core KISS-ICP library, you can just
copy paste this folder into your ROS2 workspace and build as usual. The build system will fetch
the latest stable release for you.

## Looking how to run KITTI on ROS along with KISS-ICP?

I believe you could use the python API instead, to avoid converting all the data to a format that is
not the original one. If you still insist in doing it, I've created a separate repository for this,
just clone and build [this package](https://github.com/nachovizzo/kiss_icp_kitti)
