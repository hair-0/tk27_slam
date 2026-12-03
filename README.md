# tk27_slam

MID360 SLAM and Nav2 for Ubuntu 22.04 and ROS 2 Humble. Before the event, build the workspace, put the radar JSON at `config/local/MID360_config.json`, and set up the robot in `config/robot.yaml`. [First-time setup](docs/setup.md)

In each Bash terminal, load the installed workspace from the repository root. Use the same ROS domain in all terminals. Run each long-lived command in its own tab and press Ctrl-C there to stop it.

```bash
source install/setup.bash
```

For shorter field commands, run `./tk help`. The shortcuts load the workspace automatically.

## SLAM

### By hand

Run these in order, one per tab. The first command uses the Tracer Mini driver. [Driver environment](docs/setup.md#加载运行环境)

```bash
ros2 launch tracer_base tracer_mini_base.launch.py
ros2 launch navigation_bringup robot_lidar.launch.py
ros2 launch navigation_bringup robot_slam.launch.py
ros2 launch navigation_bringup robot_rviz.launch.py
```

Select FAST-LIO2 or KISS-ICP with `slam.backend` in `config/robot.yaml`. Check that the map, scan, and TF line up in RViz2. The status command shows publisher counts and the Nav2 controller state when available.

```bash
./tk status
```

### With Map Studio

Set up the optional web dependencies and stop the manual stack before using Map Studio to start robot processes. [Map Studio setup](docs/setup.md#map-studio)

```bash
ros2 run map_studio server
```

Open `http://localhost:9080`, select **Build map**, choose the odometry backend, and start mapping. [Remote access and controls](src/map_studio/README.md)

## Navigation

For online navigation, keep `nav2.mode: slam` in `config/robot.yaml`. Once the map and scan line up in RViz2, start Nav2 in another terminal.

```bash
ros2 launch navigation_bringup robot_nav.launch.py
```

For a saved map, set `nav2.mode: mapped` and `nav2.map` in `config/robot.yaml`. Keep the driver running, stop SLAM and any existing Nav2, and run each line in its own terminal. Set the initial pose in RViz2 with **2D Pose Estimate** and check that the scan aligns with the map before sending a goal.

```bash
ros2 launch navigation_bringup robot_odom.launch.py
ros2 launch navigation_bringup robot_scan.launch.py
ros2 launch navigation_bringup robot_nav.launch.py
```

[Saved-map checks](docs/VALIDATION.md#实机保存与导航) · [Mapless navigation](docs/VALIDATION.md#无图导航与参数检查)

## Save and resume a map

Run this on the SLAM host as the user running SLAM Toolbox. Omit the name to use a timestamp. The grid and pose graph go under `data/maps/` by default. Pick a new name for each save.

```bash
./tk save site
```

To resume from `site`, set `slam.pose_graph` to `../data/maps/site` and `slam.start_pose` to the robot's `[x, y, yaw]` on that map in `config/robot.yaml`. Stop SLAM and Nav2, keep MID360 running, then start SLAM again. Remove both settings before starting a new map.

```bash
ros2 launch navigation_bringup robot_slam.launch.py
```

[Open a saved grid in RViz2](src/slam_bringup/README.md#rviz2-看图与保存) · [Verify a resumed map](docs/VALIDATION.md#位姿图续建)

## Mark poses

Use **Poses** in Map Studio, or start the editor on its own. [Map Studio setup](docs/setup.md#map-studio)

```bash
ros2 run map_studio server --no-ros
```

Open **Poses** at `http://localhost:9080`, select a map, and add a named pose.

## Record MID360 data

Record the raw point cloud and IMU to `data/bags/`. Omit the name to use a timestamp. Press Ctrl-C to finish recording.

```bash
./tk record mid360_loop
```

[Replay a bag with either SLAM backend](docs/VALIDATION.md#两套后端回放)

## Docs

[Setup](docs/setup.md) · [Structure](docs/structure.md) · [Migration](docs/Migration.md) · [Cleanup](docs/cleanup.md) · [Validation](docs/VALIDATION.md)
