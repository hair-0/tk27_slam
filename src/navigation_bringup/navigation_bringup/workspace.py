"""Locate checkout-local configuration and runtime data."""

import os
from pathlib import Path


def workspace_root():
    """Use the sourced workspace, or the working directory for source runs."""
    return Path(os.environ.get('TK27_SLAM_ROOT') or Path.cwd()).resolve()


def default_robot_config():
    return workspace_root() / 'config' / 'robot.yaml'
