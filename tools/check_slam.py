#!/usr/bin/env python3
"""Observe one Tinker SLAM run and save a JSON report when stopped with Ctrl-C."""

import argparse
import hashlib
import json
import math
import time
from pathlib import Path

import rclpy
from nav_msgs.msg import OccupancyGrid, Odometry
from rclpy.clock import Clock, ClockType
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from rclpy.utilities import remove_ros_args
from sensor_msgs.msg import LaserScan, PointCloud2
from tf2_msgs.msg import TFMessage


def stamp_ns(header):
    return header.stamp.sec * 1_000_000_000 + header.stamp.nanosec


def pose_values(position, orientation):
    return (position.x, position.y, position.z,
            orientation.x, orientation.y, orientation.z, orientation.w)


def p95(samples):
    return sorted(samples)[math.ceil(0.95 * len(samples)) - 1] if samples else None


def stamp_gap_s(newer, older):
    return (newer - older) / 1e9 if newer is not None and older is not None else None


class Stream:
    def __init__(self):
        self.stamps = []
        self.delays = []

    def put(self, stamp, now):
        self.stamps.append(stamp)
        if now:
            self.delays.append((now - stamp) / 1_000_000)

    def summary(self):
        span = (self.stamps[-1] - self.stamps[0]) / 1e9 if self.stamps else 0
        gaps = [b - a for a, b in zip(self.stamps, self.stamps[1:])]
        midpoint = len(self.delays) // 2
        return {
            'count': len(self.stamps),
            'header_rate_hz': (len(self.stamps) - 1) / span if span > 0 else None,
            'ros_delay_p95_ms': p95(self.delays),
            'first_half_ros_delay_p95_ms': p95(self.delays[:midpoint]),
            'second_half_ros_delay_p95_ms': p95(self.delays[midpoint:]) if midpoint else None,
            'max_stamp_gap_s': max(gaps) / 1e9 if gaps else None,
            'non_increasing_stamps': sum(gap <= 0 for gap in gaps),
        }


class SlamObserver(Node):
    def __init__(self):
        super().__init__('slam_observer')
        self.first_input = self.first_map = None
        self.lidar_stream = Stream()
        self.odom_stream = Stream()
        self.scan_stream = Stream()
        self.odom_poses = {}
        self.odom_tf = {}
        self.last_odom_tf_stamp = None
        self.non_increasing_odom_tf = 0
        self.unexpected_tf_edges = set()
        self.map_tf_count = 0
        self.map_versions = set()
        self.last_map_contents = None
        self.last_map_stamp = self.last_map_change_stamp = None
        self.invalid_frames = 0
        self.invalid_maps = 0
        self.peak_publishers = dict.fromkeys(('/livox/lidar', '/livox/imu', '/odometry', '/scan', '/map'), 0)
        self.create_subscription(PointCloud2, '/livox/lidar', self.on_lidar, qos_profile_sensor_data)
        self.create_subscription(Odometry, '/odometry', self.on_odometry, qos_profile_sensor_data)
        self.create_subscription(LaserScan, '/scan', self.on_scan, qos_profile_sensor_data)
        self.create_subscription(TFMessage, '/tf', self.on_tf, qos_profile_sensor_data)
        self.create_subscription(TFMessage, '/tf_static', self.on_static_tf,
                                 QoSProfile(depth=100, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.create_subscription(OccupancyGrid, '/map', self.on_map,
                                 QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.create_timer(0.5, self.sample_publishers, clock=Clock(clock_type=ClockType.STEADY_TIME))

    def sample_publishers(self):
        for topic, peak in self.peak_publishers.items():
            self.peak_publishers[topic] = max(peak, self.count_publishers(topic))

    def on_lidar(self, message):
        if self.first_input is None:
            self.first_input = time.monotonic()
        self.lidar_stream.put(stamp_ns(message.header), self.get_clock().now().nanoseconds)

    def on_odometry(self, message):
        if (message.header.frame_id, message.child_frame_id) != ('odom', 'base_link'):
            self.invalid_frames += 1
            return
        stamp = stamp_ns(message.header)
        self.odom_stream.put(stamp, self.get_clock().now().nanoseconds)
        pose = message.pose.pose
        self.odom_poses[stamp] = pose_values(pose.position, pose.orientation)

    def on_scan(self, message):
        if message.header.frame_id != 'base_link':
            self.invalid_frames += 1
            return
        self.scan_stream.put(stamp_ns(message.header), self.get_clock().now().nanoseconds)

    def on_tf(self, message):
        for stamped in message.transforms:
            frames = stamped.header.frame_id, stamped.child_frame_id
            if frames == ('odom', 'base_link'):
                stamp = stamp_ns(stamped.header)
                if self.last_odom_tf_stamp is not None and stamp <= self.last_odom_tf_stamp:
                    self.non_increasing_odom_tf += 1
                self.last_odom_tf_stamp = stamp
                tf = stamped.transform
                self.odom_tf[stamp] = pose_values(tf.translation, tf.rotation)
            elif frames == ('map', 'odom'):
                self.map_tf_count += 1
            elif stamped.child_frame_id in ('odom', 'base_link'):
                self.unexpected_tf_edges.add(' -> '.join(frames))

    def on_static_tf(self, message):
        for stamped in message.transforms:
            if stamped.child_frame_id in ('odom', 'base_link'):
                self.unexpected_tf_edges.add(f'{stamped.header.frame_id} -> {stamped.child_frame_id} (static)')

    def on_map(self, message):
        if message.header.frame_id != 'map':
            self.invalid_frames += 1
            return
        info = message.info
        cells = info.width * info.height
        if cells == 0 and not message.data:
            return
        if cells != len(message.data) or not math.isfinite(info.resolution) or info.resolution <= 0:
            self.invalid_maps += 1
            return
        if self.first_map is None:
            self.first_map = time.monotonic()
        contents = (info.width, info.height, info.resolution,
                    pose_values(info.origin.position, info.origin.orientation),
                    hashlib.sha256(bytes(message.data)).digest())
        self.last_map_stamp = stamp_ns(message.header) or None
        if contents != self.last_map_contents:
            self.last_map_change_stamp = self.last_map_stamp
            self.last_map_contents = contents
        self.map_versions.add(contents)

    def report(self):
        lidar = self.lidar_stream.summary()
        odom = self.odom_stream.summary()
        scan = self.scan_stream.summary()
        missing_odom = len(self.odom_poses.keys() - self.odom_tf.keys())
        missing_scan = sum(stamp not in self.odom_tf for stamp in self.scan_stream.stamps)
        mismatched_poses = sum(
            any(not math.isclose(a, b, rel_tol=0.0, abs_tol=1e-9)
                for a, b in zip(self.odom_poses[stamp], self.odom_tf[stamp]))
            for stamp in self.odom_poses.keys() & self.odom_tf.keys()
        )
        first_map_time = None
        if self.first_input is not None and self.first_map is not None:
            first_map_time = self.first_map - self.first_input
        displacement = None
        if odom['count'] >= 2:
            first = self.odom_poses[self.odom_stream.stamps[0]]
            last = self.odom_poses[self.odom_stream.stamps[-1]]
            displacement = math.hypot(last[0] - first[0], last[1] - first[1])
        latest_scan = self.scan_stream.stamps[-1] if self.scan_stream.stamps else None
        passed = (first_map_time is not None and first_map_time >= 0
                  and len(self.map_versions) >= 2 and self.map_tf_count > 0
                  and odom['count'] >= 2 and scan['count'] >= 2
                  and not any((lidar['non_increasing_stamps'], odom['non_increasing_stamps'],
                               scan['non_increasing_stamps'], self.non_increasing_odom_tf,
                               self.invalid_frames, self.invalid_maps, missing_odom, missing_scan,
                               mismatched_poses, self.unexpected_tf_edges))
                  and max(self.peak_publishers.values()) <= 1)
        return {
            'passed': passed,
            'first_map_after_lidar_wall_s': first_map_time,
            'distinct_maps': len(self.map_versions),
            'map_to_odom_transforms': self.map_tf_count,
            'lidar': lidar,
            'odometry': odom,
            'scan': scan,
            'invalid_frames': self.invalid_frames,
            'invalid_maps': self.invalid_maps,
            'peak_publishers': self.peak_publishers,
            'non_increasing_odom_tf_stamps': self.non_increasing_odom_tf,
            'unexpected_tf_edges': sorted(self.unexpected_tf_edges),
            'odometry_without_exact_tf': missing_odom,
            'odometry_tf_pose_mismatches': mismatched_poses,
            'scans_without_exact_tf': missing_scan,
            'lidar_end_minus_odometry_s': self.end_offset(self.odom_stream),
            'lidar_end_minus_scan_s': self.end_offset(self.scan_stream),
            'scan_end_minus_last_map_s': stamp_gap_s(latest_scan, self.last_map_stamp),
            'scan_end_minus_last_map_change_s': stamp_gap_s(latest_scan, self.last_map_change_stamp),
            'odometry_start_to_end_xy_m': displacement,
        }

    def end_offset(self, stream):
        if self.lidar_stream.stamps and stream.stamps:
            return (self.lidar_stream.stamps[-1] - stream.stamps[-1]) / 1e9
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='Path to the JSON report')
    args = parser.parse_args(remove_ros_args()[1:])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    rclpy.init()
    observer = SlamObserver()
    try:
        rclpy.spin(observer)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        observer.destroy_node()
        rclpy.try_shutdown()
    report = observer.report()
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
