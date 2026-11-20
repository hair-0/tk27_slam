"""Standalone mapping; the caller supplies LaserScan and odometry TF."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.substitutions import FindPackageShare

from slam_bringup.launch_support import read_yaml
from slam_bringup.mapping import mapping_nodes, resume_arguments


def _launch_mapping(context):
    params_file, config = read_yaml(LaunchConfiguration('params_file').perform(context))
    return mapping_nodes(context, params_file, config)


def generate_launch_description():
    default_params = PathJoinSubstitution(
        [FindPackageShare('slam_bringup'), 'config', 'slam_toolbox.yaml']
    )

    return LaunchDescription([
        DeclareLaunchArgument(
            'params_file', default_value=default_params,
            description='SLAM-only ROS parameter YAML; use /** for namespaced nodes.',
        ),
        DeclareLaunchArgument(
            'namespace', default_value='', description='Node and relative topic namespace.',
        ),
        DeclareLaunchArgument(
            'use_sim_time', default_value='false', description='Use /clock for simulation or bags.',
            choices=['true', 'false'],
        ),
        *resume_arguments(),
        OpaqueFunction(function=_launch_mapping),
    ])
