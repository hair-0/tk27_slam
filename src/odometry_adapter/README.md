# odometry_adapter

职责单一的 C++17 ROS 2 节点：把传感器坐标系中的 Odometry 转换到真实基座，
保留原消息时间，并发布同一位姿对应的 `odom → base_link`。
本包不依赖 FAST-LIO、KISS-ICP、SLAM 或导航。

输入相对话题 `odometry_in`，输出 `odometry`；由 slam_bringup 编排重映射与参数。
输入位姿及其固定轴协方差在 odom 中，速度及协方差在原 child frame 中。
位姿组合使用完整安装旋转/平移；速度包含角速度与安装偏移引起的速度差，
两种 6×6 协方差均通过对应雅可比转换并保留交叉项。

安装参数使用 `base_to_lidar.translation/quaternion`（四元数 x/y/z/w）。
`source_is_imu: true` 时还需 `lidar_to_imu.translation/rotation`（3×3 行优先矩阵），
计算 `T_base_imu = T_base_lidar × inverse(T_imu_lidar)`。
节点由同一参数发布基座到雷达及所用 IMU 坐标系的静态 TF。
调用方关闭算法自身的动态 TF，并避免其他节点重复发布这些静态 TF。

检查坐标系、数值、四元数、协方差和时间戳；非法消息报告并丢弃，重复时间戳忽略。
时间倒退会使节点退出，整体入口随之退出，重新启动后重新建立算法状态。
这些外参被视为确定常量，不传播安装标定自身的不确定度。

`rigid_body.hpp` 不依赖 ROS，可独立编译测试。离线回归覆盖安装旋转/偏移、
速度杠杆效应和协方差交叉项，包含数值扰动检查。Ubuntu 22.04 / Humble 开发环境已完整构建
并安装 ROS 节点，基座转换 CTest 通过。从 `tk27_slam` 根目录加载本机安装后查询节点并运行测试。

```bash
source install/setup.bash
ros2 pkg executables odometry_adapter
ctest --test-dir build/odometry_adapter --output-on-failure
```

两套后端的合成回放已验证 `/odometry`、scan 和动态 TF 时间戳匹配，每条基座 TF 只有一个发布者。
实机使用 `robot_mount.yaml` 中的安装参数，检查 `/odometry` 与动态 TF 表示同一位姿。在静止、直行和转向时
复查速度方向、scan 对齐、安装外参和发布者。
[双后端回放](../../docs/VALIDATION.md#两套后端回放) · [实机验收](../../docs/VALIDATION.md#实机保存与导航)
