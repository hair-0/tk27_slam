// MIT License
//
// Copyright (c) 2022 Ignacio Vizzo, Tiziano Guadagnino, Benedikt Mersch, Cyrill
// Stachniss.
//
// Permission is hereby granted, free of charge, to any person obtaining a copy
// of this software and associated documentation files (the "Software"), to deal
// in the Software without restriction, including without limitation the rights
// to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
// copies of the Software, and to permit persons to whom the Software is
// furnished to do so, subject to the following conditions:
//
// The above copyright notice and this permission notice shall be included in all
// copies or substantial portions of the Software.
//
// THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
// IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
// FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
// AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
// LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
// OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
// SOFTWARE.
#include <Eigen/Core>
#include <cmath>
#include <stdexcept>
#include <memory>
#include <sophus/se3.hpp>
#include <utility>
#include <vector>

// KISS-ICP-ROS
#include "OdometryServer.hpp"
#include "Utils.hpp"

// KISS-ICP
#include "kiss_icp/pipeline/KissICP.hpp"

// ROS 2 headers
#include <tf2_ros/static_transform_broadcaster.h>
#include <tf2_ros/transform_broadcaster.h>

#include <geometry_msgs/msg/pose_stamped.hpp>
#include <geometry_msgs/msg/transform_stamped.hpp>
#include <nav_msgs/msg/odometry.hpp>
#include <rclcpp/qos.hpp>
#include <rclcpp/rclcpp.hpp>
#include <sensor_msgs/msg/point_cloud2.hpp>
#include <std_msgs/msg/string.hpp>

namespace {
Sophus::SE3d LookupTransform(const std::string &target_frame,
                             const std::string &source_frame,
                             const std::unique_ptr<tf2_ros::Buffer> &tf2_buffer) {
    std::string err_msg;
    if (tf2_buffer->canTransform(target_frame, source_frame, tf2::TimePointZero, &err_msg)) {
        try {
            auto tf = tf2_buffer->lookupTransform(target_frame, source_frame, tf2::TimePointZero);
            return tf2::transformToSophus(tf);
        } catch (tf2::TransformException &ex) {
            RCLCPP_WARN(rclcpp::get_logger("LookupTransform"), "%s", ex.what());
        }
    }
    RCLCPP_WARN(rclcpp::get_logger("LookupTransform"), "Failed to find tf. Reason=%s",
                err_msg.c_str());
    throw std::runtime_error("Required mounting TF is missing: " + err_msg);
}
}  // namespace

namespace kiss_icp_ros {

using utils::EigenToPointCloud2;

OdometryServer::OdometryServer(const rclcpp::NodeOptions &options)
    : rclcpp::Node("kiss_icp_node", options) {
    base_frame_ = declare_parameter<std::string>("base_frame", base_frame_);
    expected_lidar_frame_ = declare_parameter<std::string>("lidar_frame", "");
    lidar_odom_frame_ = declare_parameter<std::string>("lidar_odom_frame", lidar_odom_frame_);
    publish_odom_tf_ = declare_parameter<bool>("publish_odom_tf", publish_odom_tf_);
    invert_odom_tf_ = declare_parameter<bool>("invert_odom_tf", invert_odom_tf_);
    publish_debug_clouds_ = declare_parameter<bool>("publish_debug_clouds", publish_debug_clouds_);
    publish_frame_cloud_ = declare_parameter<bool>("publish_frame_cloud", true);
    position_covariance_ = declare_parameter<double>("position_covariance", 0.1);
    orientation_covariance_ = declare_parameter<double>("orientation_covariance", 0.1);

    input_options_.deskew = declare_parameter<bool>("deskew", true);
    input_options_.time_unit = declare_parameter<int>("timestamp_unit", 3);
    input_options_.absolute = declare_parameter<bool>("timestamp_is_absolute", true);
    input_options_.max_scan_duration = declare_parameter<double>("max_scan_duration", 1.0);
    linear_velocity_covariance_ = declare_parameter<double>("linear_velocity_covariance", 1.0);
    angular_velocity_covariance_ = declare_parameter<double>("angular_velocity_covariance", 1.0);
    kiss_icp::pipeline::KISSConfig config;
    config.max_range = declare_parameter<double>("max_range", config.max_range);
    config.min_range = declare_parameter<double>("min_range", config.min_range);
    config.deskew = input_options_.deskew;
    config.voxel_size = declare_parameter<double>("voxel_size", config.max_range / 100.0);
    config.max_points_per_voxel =
        declare_parameter<int>("max_points_per_voxel", config.max_points_per_voxel);
    config.initial_threshold =
        declare_parameter<double>("initial_threshold", config.initial_threshold);
    config.min_motion_th = declare_parameter<double>("min_motion_th", config.min_motion_th);
    config.max_num_iterations =
        declare_parameter<int>("max_num_iterations", config.max_num_iterations);
    config.convergence_criterion =
        declare_parameter<double>("convergence_criterion", config.convergence_criterion);
    config.max_num_threads = declare_parameter<int>("max_num_threads", config.max_num_threads);
    min_range_ = config.min_range; max_range_ = config.max_range;
    for (double value : {config.max_range, config.min_range, config.voxel_size,
                         config.initial_threshold, config.min_motion_th, config.convergence_criterion,
                         position_covariance_, orientation_covariance_, linear_velocity_covariance_,
                         angular_velocity_covariance_, input_options_.max_scan_duration})
        if (!std::isfinite(value)) throw std::invalid_argument("KISS parameters must be finite");
    if (config.min_range < 0 || config.max_range <= config.min_range || config.voxel_size <= 0 ||
        config.max_points_per_voxel < 1 || config.initial_threshold <= 0 || config.min_motion_th < 0 ||
        config.max_num_iterations < 1 || config.convergence_criterion <= 0 || config.max_num_threads < 0 ||
        position_covariance_ <= 0 || orientation_covariance_ <= 0 || linear_velocity_covariance_ <= 0 ||
        angular_velocity_covariance_ <= 0 || input_options_.max_scan_duration <= 0 ||
        input_options_.time_unit < 0 || input_options_.time_unit > 3 || lidar_odom_frame_.empty())
        throw std::invalid_argument("Invalid KISS range, timing, registration or covariance parameters");

    // Construct the main KISS-ICP odometry node
    kiss_icp_ = std::make_unique<kiss_icp::pipeline::KissICP>(config);

    // Initialize subscribers
    pointcloud_sub_ = create_subscription<sensor_msgs::msg::PointCloud2>(
        declare_parameter<std::string>("pointcloud_topic", "pointcloud_topic"), rclcpp::SensorDataQoS(),
        std::bind(&OdometryServer::RegisterFrame, this, std::placeholders::_1));

    // Initialize publishers
    rclcpp::QoS qos((rclcpp::SystemDefaultsQoS().keep_last(1).durability_volatile()));
    odom_publisher_ = create_publisher<nav_msgs::msg::Odometry>("/kiss/odometry", qos);
    if (publish_frame_cloud_ || publish_debug_clouds_) {
        frame_publisher_ = create_publisher<sensor_msgs::msg::PointCloud2>("/kiss/frame", qos);
    }
    if (publish_debug_clouds_) {
        kpoints_publisher_ =
            create_publisher<sensor_msgs::msg::PointCloud2>("/kiss/keypoints", qos);
        map_publisher_ = create_publisher<sensor_msgs::msg::PointCloud2>("/kiss/local_map", qos);
    }

    // Initialize the transform broadcaster
    if (publish_odom_tf_) tf_broadcaster_ = std::make_unique<tf2_ros::TransformBroadcaster>(*this);
    if (!base_frame_.empty()) {
        tf2_buffer_ = std::make_unique<tf2_ros::Buffer>(this->get_clock());
        tf2_buffer_->setUsingDedicatedThread(true);
        tf2_listener_ = std::make_unique<tf2_ros::TransformListener>(*tf2_buffer_);
    }

    RCLCPP_INFO(this->get_logger(), "KISS-ICP ROS 2 odometry node initialized");
}

void OdometryServer::RegisterFrame(const sensor_msgs::msg::PointCloud2::ConstSharedPtr &msg) {
    if (msg->header.stamp.sec < 0 || msg->header.stamp.nanosec >= 1000000000 || msg->header.frame_id.empty() ||
        (!expected_lidar_frame_.empty() && msg->header.frame_id != expected_lidar_frame_)) {
        RCLCPP_WARN_THROTTLE(get_logger(), *get_clock(), 2000, "Invalid pointcloud header");
        return;
    }
    const int64_t stamp = rclcpp::Time(msg->header.stamp).nanoseconds();
    if (has_stamp_ && stamp < last_stamp_ns_) throw std::runtime_error("Cloud time moved backwards; restart odometry");
    if (has_stamp_ && stamp == last_stamp_ns_) return;
    input::Frame parsed;
    try {
        input::Cloud cloud{msg->data.data(), msg->data.size(), msg->width, msg->height,
                           msg->point_step, msg->row_step, msg->is_bigendian, {}};
        for (const auto& field : msg->fields) cloud.fields.push_back({field.name,field.offset,field.datatype,field.count});
        parsed = input::parse(cloud, stamp, input_options_);
    } catch (const std::invalid_argument& error) {
        RCLCPP_WARN_THROTTLE(get_logger(), *get_clock(), 2000, "Ignoring invalid cloud: %s", error.what());
        return;
    }
    std::vector<Eigen::Vector3d> points;
    points.reserve(parsed.points.size());
    std::size_t in_range = 0;
    for (const auto& p : parsed.points) {
        points.emplace_back(p[0],p[1],p[2]);
        const double range = points.back().norm();
        if (range > min_range_ && range < max_range_) ++in_range;
    }
    if (in_range < 6) {
        RCLCPP_WARN_THROTTLE(get_logger(), *get_clock(), 2000, "Insufficient points inside KISS range");
        return;
    }
    if (has_pose_ && parsed.reference_ns <= previous_pose_stamp_ns_) {
        throw std::runtime_error("KISS pose reference time is not increasing");
    }
    const auto [frame, keypoints] = kiss_icp_->RegisterFrame(points, parsed.timestamps);
    const Sophus::SE3d kiss_pose = kiss_icp_->pose();
    if (!kiss_pose.matrix().allFinite()) throw std::runtime_error("KISS produced a non-finite pose");
    auto header = msg->header;
    header.stamp = rclcpp::Time(parsed.reference_ns);
    PublishOdometry(kiss_pose, header);
    if (publish_frame_cloud_ || publish_debug_clouds_) PublishClouds(frame, keypoints, header);
    has_stamp_ = true; last_stamp_ns_ = stamp;
}

void OdometryServer::PublishOdometry(const Sophus::SE3d &kiss_pose,
                                     const std_msgs::msg::Header &header) {
    // If necessary, transform the ego-centric pose to the specified base_link/base_footprint frame
    const auto cloud_frame_id = header.frame_id;
    const auto egocentric_estimation = (base_frame_.empty() || base_frame_ == cloud_frame_id);
    const auto moving_frame = egocentric_estimation ? cloud_frame_id : base_frame_;
    const auto pose = [&]() -> Sophus::SE3d {
        if (egocentric_estimation) return kiss_pose;
        const Sophus::SE3d cloud2base = LookupTransform(base_frame_, cloud_frame_id, tf2_buffer_);
        return cloud2base * kiss_pose * cloud2base.inverse();
    }();

    // Broadcast the tf ---
    if (publish_odom_tf_) {
        geometry_msgs::msg::TransformStamped transform_msg;
        transform_msg.header.stamp = header.stamp;
        if (invert_odom_tf_) {
            transform_msg.header.frame_id = moving_frame;
            transform_msg.child_frame_id = lidar_odom_frame_;
            transform_msg.transform = tf2::sophusToTransform(pose.inverse());
        } else {
            transform_msg.header.frame_id = lidar_odom_frame_;
            transform_msg.child_frame_id = moving_frame;
            transform_msg.transform = tf2::sophusToTransform(pose);
        }
        tf_broadcaster_->sendTransform(transform_msg);
    }

    // publish odometry msg
    nav_msgs::msg::Odometry odom_msg;
    odom_msg.header.stamp = header.stamp;
    odom_msg.header.frame_id = lidar_odom_frame_;
    odom_msg.child_frame_id = moving_frame;
    odom_msg.pose.pose = tf2::sophusToPose(pose);
    odom_msg.pose.covariance.fill(0.0);
    odom_msg.pose.covariance[0] = position_covariance_;
    odom_msg.pose.covariance[7] = position_covariance_;
    odom_msg.pose.covariance[14] = position_covariance_;
    odom_msg.pose.covariance[21] = orientation_covariance_;
    odom_msg.pose.covariance[28] = orientation_covariance_;
    odom_msg.pose.covariance[35] = orientation_covariance_;
    // KISS has no velocity estimator: use the inter-frame SE(3) body increment.
    const int64_t reference = rclcpp::Time(header.stamp).nanoseconds();
    const double dt = static_cast<double>(reference - previous_pose_stamp_ns_) * 1e-9;
    const double covariance_scale = has_pose_ ? 1.0 : 1e6;
    if (has_pose_) {
        const auto velocity = ((previous_pose_.inverse() * pose).log() / dt).eval();
        if (!velocity.allFinite()) throw std::runtime_error("Non-finite KISS velocity");
        odom_msg.twist.twist.linear.x=velocity[0]; odom_msg.twist.twist.linear.y=velocity[1]; odom_msg.twist.twist.linear.z=velocity[2];
        odom_msg.twist.twist.angular.x=velocity[3]; odom_msg.twist.twist.angular.y=velocity[4]; odom_msg.twist.twist.angular.z=velocity[5];
    }
    for (int axis=0;axis<3;++axis) {
        odom_msg.twist.covariance[axis*6+axis]=linear_velocity_covariance_*covariance_scale;
        odom_msg.twist.covariance[(axis+3)*6+axis+3]=angular_velocity_covariance_*covariance_scale;
    }
    previous_pose_=pose; previous_pose_stamp_ns_=reference; has_pose_=true;
    odom_publisher_->publish(std::move(odom_msg));
}

void OdometryServer::PublishClouds(const std::vector<Eigen::Vector3d>& frame,
                                   const std::vector<Eigen::Vector3d>& keypoints,
                                   const std_msgs::msg::Header &header) {
    frame_publisher_->publish(std::move(EigenToPointCloud2(frame, header)));
    if (!publish_debug_clouds_) return;

    const auto kiss_map = kiss_icp_->LocalMap();
    const auto kiss_pose = kiss_icp_->pose().inverse();
    kpoints_publisher_->publish(std::move(EigenToPointCloud2(keypoints, header)));
    map_publisher_->publish(std::move(EigenToPointCloud2(kiss_map, kiss_pose, header)));
}
}  // namespace kiss_icp_ros

#include "rclcpp_components/register_node_macro.hpp"
RCLCPP_COMPONENTS_REGISTER_NODE(kiss_icp_ros::OdometryServer)
