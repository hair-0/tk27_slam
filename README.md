# tk27_slam

MID360 SLAM and Nav2 for Ubuntu 22.04 and ROS 2 Humble. Place the robot's MID360 JSON at `config/local/MID360_config.json` and edit robot settings in `config/robot.yaml`. [First-time setup](docs/setup.md)

From the repository root, load the workspace in each Bash terminal.

```bash
source install/setup.bash
```

## SLAM

### By hand

Run each line in its own terminal, in order. The first line is for a Tracer Mini with its driver environment loaded.

```bash
ros2 launch tracer_base tracer_mini_base.launch.py
ros2 launch navigation_bringup profile.launch.py component:=mid360
ros2 launch navigation_bringup profile.launch.py component:=slam
ros2 launch navigation_bringup profile.launch.py component:=rviz
```

Select FAST-LIO2 or KISS-ICP with `slam.backend` in `robot.yaml`. In RViz2, check that the map, scan, and TF line up.

### With Map Studio

Set up the optional web dependencies and stop the manual stack before using Map Studio to start robot processes. [Map Studio setup](docs/setup.md#map-studio)

```bash
ros2 run map_studio server
```

Open `http://localhost:9080`, select **Build map**, choose the odometry backend, and start mapping. [Remote access and controls](src/map_studio/README.md)

## Navigation

For online navigation, keep `nav2.mode: slam` in `config/robot.yaml`. Once the map and scan line up in RViz2, start Nav2 in another terminal.

```bash
ros2 launch navigation_bringup profile.launch.py component:=nav2
```

For a saved map, set `nav2.mode: mapped` and `nav2.map` in `config/robot.yaml`. Keep the driver running, stop SLAM and any existing Nav2, and run each line in its own terminal. Set the initial pose in RViz2.

```bash
ros2 launch navigation_bringup profile.launch.py component:=odometry
ros2 launch navigation_bringup profile.launch.py component:=scan
ros2 launch navigation_bringup profile.launch.py component:=nav2
```

[Saved-map checks](docs/VALIDATION.md#实机保存与导航) · [Mapless navigation](docs/VALIDATION.md#无图导航与参数检查)

## Save and resume a map

With SLAM running, choose a new filename prefix under `data/maps/`.

```bash
map="$PWD/data/maps/site"
ros2 run nav2_map_server map_saver_cli -f "$map"
ros2 service call /slam_toolbox/serialize_map slam_toolbox/srv/SerializePoseGraph "{filename: '$map'}"
```

To resume, set `slam.pose_graph` to the saved prefix and `slam.start_pose` to the robot's `[x, y, yaw]` on that map in `config/robot.yaml`. Stop the previous SLAM and Nav2 processes, keep MID360 running, and start SLAM again. Remove both settings before starting a new map.

```bash
ros2 launch navigation_bringup profile.launch.py component:=slam
```

[Open a saved grid in RViz2](src/slam_bringup/README.md#rviz2-看图与保存) · [Verify a resumed map](docs/VALIDATION.md#位姿图续建)

## Mark poses

Start the Map Studio editor. [Map Studio setup](docs/setup.md#map-studio)

```bash
ros2 run map_studio server --no-ros
```

Open **Poses** at `http://localhost:9080`, select a map, and add a named pose.

## Record MID360 data

```bash
ros2 bag record -o data/bags/mid360_loop /livox/lidar /livox/imu
```

[Replay a bag with either SLAM backend](docs/VALIDATION.md#两套后端回放)

## Docs

[Setup](docs/setup.md) · [Structure](docs/structure.md) · [Migration](docs/Migration.md) · [Cleanup](docs/cleanup.md) · [Validation](docs/VALIDATION.md)
