#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <memory>
#include <stdexcept>
#include <string>

#include <nav_msgs/msg/occupancy_grid.hpp>
#include <rclcpp/rclcpp.hpp>
#include <sensor_msgs/msg/laser_scan.hpp>

namespace {

using nav_msgs::msg::OccupancyGrid;
using sensor_msgs::msg::LaserScan;

class ResumeScanGate : public rclcpp::Node {
public:
    ResumeScanGate() : Node("resume_scan_gate")
    {
        map_frame_ = declare_parameter<std::string>("map_frame", "map");
        map_subscription_ = create_subscription<OccupancyGrid>(
            "map_in", rclcpp::QoS(1).reliable().transient_local(),
            [this](OccupancyGrid::ConstSharedPtr map, const rclcpp::MessageInfo& info) {
                release_scans(*map, info);
            });
        deadline_ = create_wall_timer(std::chrono::seconds(60), [] {
            throw std::runtime_error("No restored occupancy grid from slam_toolbox within 60 seconds");
        });
    }

private:
    void release_scans(const OccupancyGrid& map, const rclcpp::MessageInfo& message_info)
    {
        const auto size = static_cast<uint64_t>(map.info.width) * map.info.height;
        if (map.header.frame_id != map_frame_ || size == 0 || size != map.data.size() ||
            !std::isfinite(map.info.resolution) || map.info.resolution <= 0) {
            return;
        }
        // Humble uses the last scan stamp, which stays zero while startup scans are gated.
        if (map.header.stamp.sec != 0 || map.header.stamp.nanosec != 0) return;

        const auto& publisher_gid = message_info.get_rmw_message_info().publisher_gid;
        const auto endpoints = get_publishers_info_by_topic(map_subscription_->get_topic_name());
        const auto is_mapper = [this](const auto& endpoint) {
            return endpoint.node_name() == "slam_toolbox" && endpoint.node_namespace() == get_namespace();
        };
        if (std::count_if(endpoints.begin(), endpoints.end(), is_mapper) != 1) return;
        const bool from_mapper = std::any_of(endpoints.begin(), endpoints.end(), [&](const auto& endpoint) {
            const auto& gid = endpoint.endpoint_gid();
            return is_mapper(endpoint) && std::equal(gid.begin(), gid.end(), publisher_gid.data);
        });
        if (!from_mapper) return;

        scan_publisher_ = create_publisher<LaserScan>("scan_out", rclcpp::SensorDataQoS());
        scan_subscription_ = create_subscription<LaserScan>(
            "scan_in", rclcpp::SensorDataQoS(),
            [this](LaserScan::ConstSharedPtr scan) { scan_publisher_->publish(*scan); });
        if (std::string(scan_subscription_->get_topic_name()) == scan_publisher_->get_topic_name()) {
            throw std::runtime_error("Resume scan input and output must resolve to different topics");
        }
        deadline_->cancel();
        map_subscription_.reset();
        RCLCPP_INFO(get_logger(), "Restored occupancy grid received; forwarding scans to slam_toolbox");
    }

    std::string map_frame_;
    rclcpp::TimerBase::SharedPtr deadline_;
    rclcpp::Subscription<OccupancyGrid>::SharedPtr map_subscription_;
    rclcpp::Publisher<LaserScan>::SharedPtr scan_publisher_;
    rclcpp::Subscription<LaserScan>::SharedPtr scan_subscription_;
};

}  // namespace

int main(int argc, char** argv)
{
    rclcpp::init(argc, argv);
    int result = 0;
    try {
        rclcpp::spin(std::make_shared<ResumeScanGate>());
    } catch (const std::exception& error) {
        RCLCPP_FATAL(rclcpp::get_logger("resume_scan_gate"), "%s", error.what());
        result = 1;
    }
    rclcpp::shutdown();
    return result;
}
