#!/usr/bin/env python3
"""Short field commands for ROS graph status and map archives."""

import argparse
from contextlib import contextmanager
from datetime import datetime
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time


TOPICS = ('/livox/lidar', '/livox/imu', '/odometry', '/scan', '/map')
SUFFIXES = ('.pgm', '.data', '.posegraph', '.yaml')
DISCOVERY_SECONDS = 1.0
STATE_SECONDS = 0.5
SERVICE_WAIT_SECONDS = 3.0
SAVE_SECONDS = 15.0


@contextmanager
def ros_node():
    import rclpy
    from rclpy.executors import ExternalShutdownException

    rclpy.init(args=[])
    node = None
    try:
        node = rclpy.create_node('tk_field_ops', enable_rosout=False,
                                 start_parameter_services=False)
        yield node
    except ExternalShutdownException as error:
        raise KeyboardInterrupt from error
    finally:
        if node is not None:
            node.destroy_node()
        rclpy.try_shutdown()


def call_service(node, client, request, *, wait_seconds, response_seconds):
    import rclpy

    if not client.wait_for_service(timeout_sec=wait_seconds):
        raise RuntimeError(f'{client.srv_name} was not discovered within {wait_seconds:g} s')
    future = client.call_async(request)
    rclpy.spin_until_future_complete(node, future, timeout_sec=response_seconds)
    if not future.done():
        future.cancel()
        raise RuntimeError(f'{client.srv_name} did not answer within {response_seconds:g} s')
    return future.result()


def controller_state(node):
    if ('controller_server', '/') not in node.get_node_names_and_namespaces():
        return 'not discovered'
    try:
        from lifecycle_msgs.srv import GetState

        client = node.create_client(GetState, '/controller_server/get_state')
        result = call_service(node, client, GetState.Request(),
                              wait_seconds=STATE_SECONDS, response_seconds=STATE_SECONDS)
    except (ImportError, RuntimeError):
        return 'discovered, state unavailable'
    return result.current_state.label


def status(node):
    time.sleep(DISCOVERY_SECONDS)
    print('Topic             Publishers')
    for topic in TOPICS:
        print(f'{topic:<18}{node.count_publishers(topic)}')
    print(f'/controller_server {controller_state(node)}')


def map_name(value):
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_-]{0,99}', value):
        raise argparse.ArgumentTypeError(
            'map name must start with a letter, digit or underscore '
            'and use up to 100 letters, digits, underscores or hyphens')
    return value


def save_grid(staged):
    from ament_index_python.packages import get_package_prefix

    # Invoke the installed executable directly so the timeout also kills it.
    executable = Path(get_package_prefix('nav2_map_server')) / 'lib/nav2_map_server/map_saver_cli'
    command = [str(executable), '-t', '/map', '-f', str(staged), '--fmt', 'pgm', '--mode', 'trinary']
    try:
        subprocess.run(command, check=True, timeout=SAVE_SECONDS)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f'Map Saver did not finish within {SAVE_SECONDS:g} s') from error
    except subprocess.CalledProcessError as error:
        raise RuntimeError(f'Map Saver exited with code {error.returncode}') from error


def save_posegraph(node, staged):
    from slam_toolbox.srv import SerializePoseGraph

    client = node.create_client(SerializePoseGraph, '/slam_toolbox/serialize_map')
    request = SerializePoseGraph.Request(filename=str(staged))
    result = call_service(node, client, request,
                          wait_seconds=SERVICE_WAIT_SECONDS, response_seconds=SAVE_SECONDS)
    if result.result != SerializePoseGraph.Response.RESULT_SUCCESS:
        raise RuntimeError(f'SLAM Toolbox could not serialize the pose graph (code {result.result})')


def check_archive(staged):
    import yaml

    for suffix in SUFFIXES:
        file = staged.with_suffix(suffix)
        if not file.is_file() or file.stat().st_size == 0:
            raise RuntimeError(f'save did not produce a nonempty {file.name}')
    metadata = staged.with_suffix('.yaml')
    try:
        grid = yaml.safe_load(metadata.read_text(encoding='utf-8'))
    except (UnicodeError, yaml.YAMLError) as error:
        raise RuntimeError(f'could not read {metadata.name}: {error}') from error
    image = grid.get('image') if isinstance(grid, dict) else None
    if not isinstance(image, str) or (metadata.parent / image).resolve() != staged.with_suffix('.pgm'):
        raise RuntimeError(f'{metadata.name} does not refer to the saved PGM')
    if image != staged.with_suffix('.pgm').name:
        grid['image'] = staged.with_suffix('.pgm').name
        metadata.write_text(yaml.safe_dump(grid, sort_keys=False), encoding='utf-8')


def publish_archive(staged, base):
    files = [(staged.with_suffix(suffix), base.with_suffix(suffix)) for suffix in SUFFIXES]
    try:
        # Link without replacement and expose the map YAML last.
        for source, destination in files:
            os.link(source, destination)
    except (OSError, KeyboardInterrupt):
        for source, destination in reversed(files):
            try:
                if not destination.is_symlink() and destination.samefile(source):
                    destination.unlink()
            except FileNotFoundError:
                pass
        raise


def save(node, name):
    from map_studio.poses import default_maps_dir

    directory = default_maps_dir().resolve()
    if not os.environ.get('MAP_STUDIO_MAPS_DIR'):
        directory.mkdir(parents=True, exist_ok=True)
    if not directory.is_dir():
        raise RuntimeError(f'maps directory does not exist or is not a directory: {directory}')
    base = directory / name
    for suffix in (*SUFFIXES, '.poses.yaml'):
        if os.path.lexists(base.with_suffix(suffix)):
            raise FileExistsError(f'map file already exists: {base.with_suffix(suffix)}')
    with tempfile.TemporaryDirectory(prefix='.tk-save-', dir=directory) as staging:
        staged = Path(staging) / name
        save_grid(staged)
        save_posegraph(node, staged)
        check_archive(staged)
        publish_archive(staged, base)
    print(f'Saved {base} (.yaml, .pgm, .posegraph, .data)')


def main(argv=None):
    parser = argparse.ArgumentParser(prog='tk')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('status')
    save_parser = commands.add_parser('save')
    save_parser.add_argument('name', nargs='?', type=map_name)
    args = parser.parse_args(argv)
    try:
        with ros_node() as node:
            if args.command == 'status':
                status(node)
            else:
                save(node, args.name or datetime.now().strftime('map-%Y%m%d-%H%M%S'))
    except KeyboardInterrupt:
        return 130
    except (ImportError, LookupError, OSError, RuntimeError) as error:
        print(f'tk {args.command}: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
