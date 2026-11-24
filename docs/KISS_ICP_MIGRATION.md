# KISS-ICP 算法包迁移

2026-10-14，迁入旧工程的 ROS 2 wrapper 和 C++ core 共 43 个文件，包名
`kiss_icp`，可执行文件 `kiss_icp_node`。原来源目录最近提交为
`f835e956a2ae5821bc18afb7d398bd10cc37ce67`；原文件及校验值见
[kiss_icp_reference_checksums.json](kiss_icp_reference_checksums.json)。
旧工程未修改，作者及 MIT 许可证保留。未迁入 Python API、评估工具、驱动。

统一入口使用 `slam_bringup/config/kiss_icp.yaml`，可在 `robot.yaml` 中选择 `slam.backend: kiss_icp`。旧 launch 与参数保留为来源参考。输入读取、去畸变、配准、输出和构建修正集中记录在清理文档中。[现行接口与参数](cleanup.md#kiss-icp) · [整车配置](setup.md#整车配置)

## 验证边界

实际生产点云解析头文件已通过 GCC C++17 严格警告编译和 23 项离线断言，
覆盖绝对/相对时间、去畸变中点、过滤后的点时配对、未对齐字段、大小端、
组织点云行填充，以及异常字段/时间/布局。
启动脚本、配置、依赖与来源校验完成静态检查。
已在 Ubuntu 22.04 / Humble 重新编译并运行全部 23 条断言。依赖清单、包来源检查和 CTest 命令见环境准备和清理记录。[系统依赖](setup.md#ubuntu-2204-系统依赖) · [构建和验证](cleanup.md#构建和验证记录)

组合入口已用合成点云验证基座里程计、scan 时间戳与 TF 匹配、SLAM Toolbox 出图、地图保存和位姿图续建。
目标机用 MID360 实时 `/livox/lidar` 检查 ICP 退化、速度估计、运行延迟及地图质量。
需要重复比较两套后端时，录制原始数据并使用同一份录包、几何配置和回放速率。
[上车前开发机复验](VALIDATION.md#上车前开发机复验) · [实机与导航](VALIDATION.md#实机保存与导航)
