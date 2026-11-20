#include <algorithm>
#include <functional>
#include <memory>
#include <string>
#include <vector>
#include <geometry_msgs/msg/transform_stamped.hpp>
#include <nav_msgs/msg/odometry.hpp>
#include <rclcpp/rclcpp.hpp>
#include <tf2_ros/static_transform_broadcaster.h>
#include <tf2_ros/transform_broadcaster.h>
#include "odometry_adapter/rigid_body.hpp"

namespace oa = odometry_adapter;
class BaseOdometryNode : public rclcpp::Node {
public:
    BaseOdometryNode() : Node("base_odometry") {
        odom_=declare_parameter<std::string>("odom_frame","odom");
        base_=declare_parameter<std::string>("base_frame","base_link");
        lidar_=declare_parameter<std::string>("lidar_frame","livox360");
        imu_=declare_parameter<std::string>("imu_frame","lidar_odom_base");
        const bool from_imu=declare_parameter<bool>("source_is_imu",true);
        const std::vector<std::string> frames{odom_,base_,lidar_,imu_};
        for (const auto& frame:frames)
            if (frame.empty() || frame.front()=='/' || frame.find_first_of(" \t\r\n")!=std::string::npos || std::count(frames.begin(),frames.end(),frame)!=1)
                throw std::invalid_argument("Odometry and sensor frame IDs must be distinct, nonempty relative IDs");
        source_=from_imu?imu_:lidar_;
        const oa::Pose base_lidar{array_parameter<3>("base_to_lidar.translation"),oa::unit(array_parameter<4>("base_to_lidar.quaternion"))};
        mount_=base_lidar;
        std::vector<geometry_msgs::msg::TransformStamped> mounts{transform(base_lidar,base_,lidar_)};
        if (from_imu) {
            const oa::Pose imu_lidar{array_parameter<3>("lidar_to_imu.translation"),oa::quaternion(array_parameter<9>("lidar_to_imu.rotation"))};
            mount_=oa::compose(base_lidar,oa::inverse(imu_lidar));
            mounts.push_back(transform(mount_,base_,imu_));
        }
        static_tf_=std::make_unique<tf2_ros::StaticTransformBroadcaster>(*this);
        static_tf_->sendTransform(mounts);
        tf_=std::make_unique<tf2_ros::TransformBroadcaster>(*this);
        publisher_=create_publisher<nav_msgs::msg::Odometry>("odometry",rclcpp::QoS(10));
        subscription_=create_subscription<nav_msgs::msg::Odometry>("odometry_in",rclcpp::SensorDataQoS(),
            std::bind(&BaseOdometryNode::receive,this,std::placeholders::_1));
    }
private:
    template<std::size_t N> std::array<double,N> array_parameter(const std::string& name) {
        const auto values=declare_parameter<std::vector<double>>(name,std::vector<double>{});
        if (values.size()!=N) throw std::invalid_argument(name+" has the wrong number of values");
        std::array<double,N> result;
        std::copy(values.begin(),values.end(),result.begin()); oa::require_finite(result);
        return result;
    }
    geometry_msgs::msg::TransformStamped transform(const oa::Pose& pose,const std::string& parent,const std::string& child) {
        geometry_msgs::msg::TransformStamped tf;
        tf.header.stamp=now(); tf.header.frame_id=parent; tf.child_frame_id=child;
        tf.transform.translation.x=pose.position[0]; tf.transform.translation.y=pose.position[1]; tf.transform.translation.z=pose.position[2];
        tf.transform.rotation.x=pose.orientation[0]; tf.transform.rotation.y=pose.orientation[1]; tf.transform.rotation.z=pose.orientation[2]; tf.transform.rotation.w=pose.orientation[3];
        return tf;
    }
    void receive(const nav_msgs::msg::Odometry::ConstSharedPtr msg) {
        try {
            if (msg->header.frame_id!=odom_ || msg->child_frame_id!=source_ || msg->header.stamp.sec<0 || msg->header.stamp.nanosec>=1000000000)
                throw std::invalid_argument("Unexpected source frame or timestamp");
            const int64_t stamp=rclcpp::Time(msg->header.stamp).nanoseconds();
            if (has_stamp_ && stamp<last_stamp_) throw std::runtime_error("Odometry time moved backwards; restart the whole odometry launch");
            if (has_stamp_ && stamp==last_stamp_) return;
            const auto& p=msg->pose.pose; const auto& t=msg->twist.twist;
            const oa::Odometry input{{{p.position.x,p.position.y,p.position.z},{p.orientation.x,p.orientation.y,p.orientation.z,p.orientation.w}},
                {t.linear.x,t.linear.y,t.linear.z,t.angular.x,t.angular.y,t.angular.z},msg->pose.covariance,msg->twist.covariance};
            const auto result=oa::to_base(input,mount_);
            auto output=*msg; output.child_frame_id=base_;
            auto& pose=output.pose.pose;
            pose.position.x=result.pose.position[0]; pose.position.y=result.pose.position[1]; pose.position.z=result.pose.position[2];
            pose.orientation.x=result.pose.orientation[0]; pose.orientation.y=result.pose.orientation[1]; pose.orientation.z=result.pose.orientation[2]; pose.orientation.w=result.pose.orientation[3];
            output.twist.twist.linear.x=result.twist[0]; output.twist.twist.linear.y=result.twist[1]; output.twist.twist.linear.z=result.twist[2];
            output.twist.twist.angular.x=result.twist[3]; output.twist.twist.angular.y=result.twist[4]; output.twist.twist.angular.z=result.twist[5];
            output.pose.covariance=result.pose_covariance; output.twist.covariance=result.twist_covariance;
            auto tf=transform(result.pose,odom_,base_); tf.header.stamp=msg->header.stamp;
            publisher_->publish(output); tf_->sendTransform(tf);
            last_stamp_=stamp; has_stamp_=true;
        } catch (const std::invalid_argument& error) {
            RCLCPP_WARN_THROTTLE(get_logger(),*get_clock(),2000,"Ignoring invalid sensor odometry: %s",error.what());
        }
    }
    std::string odom_,base_,lidar_,imu_,source_;
    oa::Pose mount_{};
    int64_t last_stamp_=0; bool has_stamp_=false;
    rclcpp::Publisher<nav_msgs::msg::Odometry>::SharedPtr publisher_;
    rclcpp::Subscription<nav_msgs::msg::Odometry>::SharedPtr subscription_;
    std::unique_ptr<tf2_ros::StaticTransformBroadcaster> static_tf_;
    std::unique_ptr<tf2_ros::TransformBroadcaster> tf_;
};
int main(int argc,char** argv) {
    rclcpp::init(argc,argv);
    try { rclcpp::spin(std::make_shared<BaseOdometryNode>()); }
    catch (const std::exception& error) {
        RCLCPP_FATAL(rclcpp::get_logger("base_odometry"),"%s",error.what());
        rclcpp::shutdown(); return 1;
    }
    rclcpp::shutdown(); return 0;
}
