# KISS-ICP 迁移及接口清理

2026-10-14，迁入旧工程的 ROS 2 wrapper 和 C++ core 共 43 个文件，包名
`kiss_icp`，可执行文件 `kiss_icp_node`。原来源目录最近提交为
`f835e956a2ae5821bc18afb7d398bd10cc37ce67`；原文件及校验值见
[kiss_icp_reference_checksums.json](kiss_icp_reference_checksums.json)。
旧工程未修改，作者及 MIT 许可证保留。未迁入 Python API、评估工具、驱动。

## 审查与修正

检查了 ROS 输入/输出、逐点时间处理、去畸变、配准、体素局部地图、阈值更新及构建。
这是一轮针对接口和明确缺陷的审查，不代表整个算法或实机效果已验收。

- 新原始点云读取检查字段布局/类型、行间填充、大小端及有限数值，使用 memcpy
  读取未对齐的 Livox 时间戳。过滤无效几何及不可信 Livox tag，保持点与时间配对。
- 去畸变必须提供有效逐点时间，不再静默回退。拒绝空扫描、零时间跨度、错单位及
  超出扫描时间范围的点时间。支持 timestamp/time/t，FLOAT64/FLOAT32/UINT32。
- 默认当前 Livox 数据为绝对纳秒，换数据源需明确设置单位和绝对/相对标志。
  KISS 现有去畸变使用扫描中点作为参考，发布点云和里程计也使用该参考时间。
- 忽略重复消息；时间倒退退出，需要重启整条里程计链路。
- 填写相邻位姿 SE(3) 增量除以时间得到的机体速度。首帧没有速度估计，给予大
  协方差；后续速度及位姿协方差是显式可配置的启发值，不是 ICP 求解器的后验估计。
- 缺少安装 TF 时不再使用单位变换。新标准入口保留雷达原生位姿，统一由
  odometry_adapter 处理基座适配，算法内部不查找安装 TF。
- ICP 对少于六个对应点、退化线性系统及非有限增量明确报错并退出。
  保留配准残差、雅可比、鲁棒核、去畸变和局部地图更新公式；没有引入新算法。
- 单独控制当前帧点云发布，关键点和局部地图默认关闭，避免建图输入依赖诊断开关。
- 关闭诊断时跳过局部地图副本的生成。扫描中点倒退时，在 ICP 更新局部地图前退出。
- ROS 包直接使用随包 C++ core；Eigen3、Sophus、TBB、tsl-robin-map 必须事先提供。
  构建不下载另一份算法或依赖。原第三方脚本保留作来源记录，当前构建不调用它们。

## 新运行基线

运行配置位于 `slam_bringup/config/kiss_icp.yaml`，从统一入口选择 `backend:=kiss_icp`。
原旧 launch 仍是参考资源，不由统一入口调用，含旧调参值。
新的最小距离 0.5 m、体素 0.2 m、启用 deskew，替代旧配置的 5 m、1 m 和关闭 deskew。
这些数值是录包比较的起点，尚未证明优于 FAST-LIO2 或旧配置。
默认发布完整去畸变当前帧；关键点体素降采样用于配准，不直接作为二维 scan 的输入。

## 验证边界

实际生产点云解析头文件已通过 GCC C++17 严格警告编译和 23 项离线断言，
覆盖绝对/相对时间、去畸变中点、过滤后的点时配对、未对齐字段、大小端、
组织点云行填充，以及异常字段/时间/布局。
启动脚本、配置、依赖与来源校验完成静态检查。
已在 Ubuntu 22.04 / Humble 重新编译并运行全部 23 条断言。系统依赖包括
`ros-humble-sophus`、`libtbb-dev` 和 `robin-map-dev`。标准构建后，从 `tk27_slam` 根目录核对
`kiss_icp_node` 来自 `install/kiss_icp`，并运行 CTest。
[系统依赖](VALIDATION.md#ubuntu-2204-系统依赖) · [标准构建](../README.md#构建)

```bash
source install/setup.bash
ros2 pkg prefix kiss_icp
ros2 pkg executables kiss_icp
ctest --test-dir build/kiss_icp --output-on-failure
```

组合入口已用合成点云验证基座里程计、scan 时间戳与 TF 匹配、SLAM Toolbox 出图、地图保存和位姿图续建。
目标机用 MID360 实时 `/livox/lidar` 检查 ICP 退化、速度估计、运行延迟及地图质量。
需要重复比较两套后端时，录制原始数据并使用同一份录包、几何配置和回放速率。
[上车前开发机复验](VALIDATION.md#上车前开发机复验) · [实机与导航](VALIDATION.md#实机保存与导航)
