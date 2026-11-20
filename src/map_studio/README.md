# Map Studio

Map Studio 迁自 `tk26_navigation/src/map_studio`，提供建图控制、地图保存、续建、浏览编辑、命名位姿及有图定位。服务只监听本机，远程使用 SSH 端口转发。实机的建图、保存、续建和 Nav2 联动可独立通过 RViz2 和命令行验收。 [RViz2 使用说明](../slam_bringup/README.md#rviz2-看图与保存)

Ubuntu 22.04 / Humble 开发环境已构建并安装包含续建和起始位姿的网页，66 项前端测试通过。
安装 ROS 依赖后，10 项隔离域 ROS I/O 测试通过。HTTP 接口和浏览器联调还需 Python Web 依赖。
[本机验证](../../docs/VALIDATION.md#map-studio-源码验证)

## 安装与运行

要在本机使用浏览器界面，先用 Node 构建网页，再从 `tk27_slam` 根目录执行标准构建。
colcon 会把生成的 `web/dist` 装到 `map_studio` 的 share 目录。 [标准构建](../../README.md#构建)

```bash
(
  cd src/map_studio/web
  npm ci
  npm run build
)
```

Python 环境使用与 Humble 的 `rclpy` 匹配的系统 Python，创建虚拟环境需安装 `python3-venv`。
使用实机 profile 时，先加载底盘驱动环境，使 `tracer_base` 可查，再加载本机的导航安装环境。
将 `--mid360-config` 指向该车的 JSON。

```bash
venv="$HOME/.venvs/nav-clean-map-studio"
python3 -m venv --system-site-packages "$venv"
"$venv/bin/python" -m pip install -r src/map_studio/requirements.txt
export MAP_STUDIO_PYTHON="$venv/bin/python"

source install/setup.bash
mkdir -p "${MAP_STUDIO_MAPS_DIR:-$HOME/.local/share/tk27_slam/maps}"
ros2 run map_studio server --mid360-config /path/to/MID360_config.json
```

通过 `http://localhost:9080` 打开界面。已有地图目录可直接传给 `--maps-dir`。也可设置 `MAP_STUDIO_MAPS_DIR`，让服务和决策代码中的 `load_poses` 使用同一个目录。两者默认使用 `~/.local/share/tk27_slam/maps`。仅浏览、编辑地图和位姿时可加 `--no-ros`。通过 `--port` 或 `--web-dir` 可调整端口或静态资源目录。

## 启停、保存与定位

- **实机建图**在 Build 页选择 FAST-LIO2 或 KISS-ICP。启动 profile 会检查 `can0` 和 MID360 配置路径，然后管理 Tracer 底盘、独立 MID360、使用实时数据的组合 SLAM 和地图保存服务。切换到此入口前结束手动启动的同名进程，保持 `/scan`、`/map` 与各段 TF 的发布者唯一。停建图会结束该 profile 的进程。
- **保存地图**用新名称保存栅格 `.yaml`/`.pgm` 和位姿图 `.posegraph`/`.data`，保存在 `--maps-dir`。栅格和位姿图的结果分别反馈。
- **有图定位**在 Poses 页为选定地图执行 Localize。实机使用 FAST-LIO2 基座里程计及 scan，再由 `tk27_slam` 的 Nav2 入口加载地图。启动后可设置 AMCL 初始位姿。
- **仿真**先启动 tinker-sim，再用 `ros2 launch map_studio sim_base.launch.py project_root:=/path/to/tinker-sim` 指定实际源码路径。也可设置环境变量 `TINKER_SIM_ROOT`。sim profile 使用仿真基座的 `/scan` 和 `odometry/filtered`，统一使用仿真时间。

栅格图保存使用 Nav2 的 `map_saver` 节点及生命周期管理器，位姿图保存使用 SLAM Toolbox 的序列化服务。[Nav2 Humble 保存服务启动参考](https://github.com/ros-navigation/navigation2/blob/humble/nav2_map_server/launch/map_saver_server.launch.py)

## 续建接口

通过现有的 `POST /api/procs/start` 启动续建。保持 `/api/ws` 的控制会话连接，并把 `hello` 消息中的 `client_id` 放入请求头 `X-Client-Id`，同时传入地图名和基座起始位姿。

```json
{
  "mode": "mapping",
  "target": "robot",
  "odom": "fast",
  "map_name": "site",
  "start_pose": {"x": 1.2, "y": -0.4, "yaw": 1.57}
}
```

`map_name` 对应地图目录里的 `site.posegraph` 和 `site.data`。位姿是旧图坐标中的米和弧度。仿真可传 `"target": "sim"` 并省略 `odom`。恢复时继续使用 [SLAM 的地图加载与 scan 放行流程](../slam_bringup/README.md#从位姿图继续建图)。

Build map 页会列出有完整位姿图文件对的地图。选图后，在地图上点击机器人所在位置并沿朝向拖动，再点 Continue mapping。修改前端后，在 `web` 中以 Node 20 或更新版本运行测试并重打包，再用 colcon 安装网页。 [迁移计划](../../docs/TODO.md)

## 验收顺序

1. 从已构建的 `tk27_slam` 加载 `install/setup.bash`。在测试地图目录放一份 `.yaml` 和其图像，使用 `ros2 run map_studio server --no-ros --maps-dir /path/to/test_maps`，在浏览器验证地图、编辑另存和命名位姿。
2. 补齐 FastAPI、Nav2 消息、SLAM Toolbox 等依赖，在测试 ROS 域运行 `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 "$MAP_STUDIO_PYTHON" -m pytest -q src/map_studio/test`。真实 ROS 测试使用本机隔离域。
3. 在仿真联调中验证双页面控制权、建图启停、地图保存、续建起始位姿和控制页面断开后释放控制。验证建图进程失败后界面显示错误且可重新启动。tinker-sim 使用 `/clock`，检查 scan、基座里程计和 TF 的时间一致。
4. 在实机端复测建图与归档操作。位姿图须实际加载、对齐、扩建并另存。 [实机与续建验收](../../docs/VALIDATION.md#位姿图续建)
