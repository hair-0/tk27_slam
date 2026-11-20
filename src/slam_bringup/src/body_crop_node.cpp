#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

#include <rclcpp/rclcpp.hpp>
#include <sensor_msgs/msg/point_cloud2.hpp>
#include <sensor_msgs/point_cloud2_iterator.hpp>
#include <tf2/LinearMath/Transform.h>
#include <tf2/exceptions.h>
#include <tf2_ros/buffer.h>
#include <tf2_ros/transform_listener.h>

namespace {

using sensor_msgs::msg::PointCloud2;
using sensor_msgs::msg::PointField;
using Point = std::array<float, 3>;
constexpr size_t point_bytes = 3 * sizeof(float);
constexpr std::array<const char*, 3> axes{"x", "y", "z"};

bool native_big_endian()
{
    const uint16_t one = 1;
    return *reinterpret_cast<const unsigned char*>(&one) == 0;
}

std::array<uint32_t, 3> xyz_offsets(const PointCloud2& cloud)
{
    std::array<uint32_t, 3> offsets{};
    for (size_t axis = 0; axis < axes.size(); ++axis) {
        const auto field = std::find_if(cloud.fields.begin(), cloud.fields.end(),
            [axis](const PointField& f) { return f.name == axes[axis]; });
        if (field == cloud.fields.end() || field->datatype != PointField::FLOAT32 ||
            field->count != 1 || cloud.point_step < sizeof(float) ||
            field->offset > cloud.point_step - sizeof(float)) {
            throw std::invalid_argument("Expected valid FLOAT32 x/y/z fields");
        }
        offsets[axis] = field->offset;
    }
    return offsets;
}

float read_float(const uint8_t* data, bool swap_bytes)
{
    std::array<uint8_t, sizeof(float)> bytes;
    std::memcpy(bytes.data(), data, bytes.size());
    if (swap_bytes) {
        std::reverse(bytes.begin(), bytes.end());
    }
    float value;
    std::memcpy(&value, bytes.data(), bytes.size());
    return value;
}

class BodyCropNode : public rclcpp::Node {
public:
    BodyCropNode()
        : Node("body_crop"), buffer_(get_clock()), listener_(buffer_)
    {
        base_frame_ = declare_parameter<std::string>("base_frame", "base_link");
        minimum_ = declare_bound("min_xyz");
        maximum_ = declare_bound("max_xyz");
        for (size_t axis = 0; axis < axes.size(); ++axis) {
            if (minimum_[axis] >= maximum_[axis]) {
                throw std::invalid_argument("Each min_xyz component must be less than max_xyz");
            }
        }

        publisher_ = create_publisher<PointCloud2>("cloud_out", rclcpp::SensorDataQoS());
        subscription_ = create_subscription<PointCloud2>("cloud_in", rclcpp::SensorDataQoS(),
            [this](PointCloud2::ConstSharedPtr cloud) { receive(*cloud); });
    }

private:
    Point declare_bound(const std::string& name)
    {
        const auto values = declare_parameter<std::vector<double>>(name, std::vector<double>{});
        if (values.size() != axes.size() || std::any_of(values.begin(), values.end(),
                [](double value) { return !std::isfinite(value) ||
                    std::abs(value) > std::numeric_limits<float>::max(); })) {
            throw std::invalid_argument(name + " must contain three finite float bounds");
        }
        return {static_cast<float>(values[0]), static_cast<float>(values[1]),
            static_cast<float>(values[2])};
    }

    void receive(const PointCloud2& cloud)
    {
        try {
            const auto filtered = crop(cloud);
            if (filtered.width == 0) {
                // The scan converter iterates over cloud data even when it is empty.
                RCLCPP_WARN_THROTTLE(get_logger(), *get_clock(), 2000,
                    "Skipping cloud with no finite points outside the body crop");
                return;
            }
            publisher_->publish(filtered);
        } catch (const tf2::TransformException& error) {
            RCLCPP_WARN_THROTTLE(get_logger(), *get_clock(), 2000,
                "Skipping cloud without a transform to %s at its timestamp: %s",
                base_frame_.c_str(), error.what());
        } catch (const std::invalid_argument& error) {
            RCLCPP_WARN_THROTTLE(get_logger(), *get_clock(), 2000,
                "Skipping invalid crop input: %s", error.what());
        }
    }

    PointCloud2 crop(const PointCloud2& cloud)
    {
        if (cloud.header.frame_id.empty() || cloud.header.stamp.sec < 0 ||
            cloud.header.stamp.nanosec >= 1'000'000'000) {
            throw std::invalid_argument("Invalid PointCloud2 frame or timestamp");
        }
        const auto offsets = xyz_offsets(cloud);
        const auto count = static_cast<uint64_t>(cloud.width) * cloud.height;
        if (cloud.row_step < static_cast<uint64_t>(cloud.width) * cloud.point_step ||
            cloud.data.size() != static_cast<uint64_t>(cloud.height) * cloud.row_step ||
            count > std::numeric_limits<uint32_t>::max() / point_bytes) {
            throw std::invalid_argument("Invalid PointCloud2 dimensions or data length");
        }

        auto transform = tf2::Transform::getIdentity();
        if (cloud.header.frame_id != base_frame_) {
            const auto stamped = buffer_.lookupTransform(base_frame_, cloud.header.frame_id,
                rclcpp::Time(cloud.header.stamp));
            const auto& q = stamped.transform.rotation;
            const auto& t = stamped.transform.translation;
            transform.setRotation(tf2::Quaternion(q.x, q.y, q.z, q.w));
            transform.setOrigin(tf2::Vector3(t.x, t.y, t.z));
        }

        PointCloud2 output;
        output.header = cloud.header;
        output.header.frame_id = base_frame_;
        output.height = 1;
        output.is_bigendian = native_big_endian();
        output.is_dense = true;
        sensor_msgs::PointCloud2Modifier modifier(output);
        modifier.setPointCloud2Fields(3, "x", 1, PointField::FLOAT32,
            "y", 1, PointField::FLOAT32, "z", 1, PointField::FLOAT32);
        output.data.reserve(count * point_bytes);
        const bool swap_bytes = cloud.is_bigendian != output.is_bigendian;

        for (uint32_t row = 0; row < cloud.height && cloud.width > 0; ++row) {
            const auto* data = cloud.data.data() + static_cast<size_t>(row) * cloud.row_step;
            for (uint32_t col = 0; col < cloud.width; ++col, data += cloud.point_step) {
                const auto p = transform * tf2::Vector3(read_float(data + offsets[0], swap_bytes),
                    read_float(data + offsets[1], swap_bytes), read_float(data + offsets[2], swap_bytes));
                Point xyz{static_cast<float>(p.x()), static_cast<float>(p.y()), static_cast<float>(p.z())};
                if (!std::all_of(xyz.begin(), xyz.end(), [](float x) { return std::isfinite(x); })) {
                    continue;
                }
                const bool on_body = xyz[0] >= minimum_[0] && xyz[0] <= maximum_[0] &&
                    xyz[1] >= minimum_[1] && xyz[1] <= maximum_[1] &&
                    xyz[2] >= minimum_[2] && xyz[2] <= maximum_[2];
                if (!on_body) {
                    const auto* bytes = reinterpret_cast<const uint8_t*>(xyz.data());
                    output.data.insert(output.data.end(), bytes, bytes + point_bytes);
                }
            }
        }
        output.width = output.data.size() / point_bytes;
        output.row_step = output.data.size();
        return output;
    }

    std::string base_frame_;
    Point minimum_;
    Point maximum_;
    tf2_ros::Buffer buffer_;
    tf2_ros::TransformListener listener_;
    rclcpp::Publisher<PointCloud2>::SharedPtr publisher_;
    rclcpp::Subscription<PointCloud2>::SharedPtr subscription_;
};

}  // namespace

int main(int argc, char** argv)
{
    rclcpp::init(argc, argv);
    int result = 0;
    try {
        rclcpp::spin(std::make_shared<BodyCropNode>());
    } catch (const std::exception& error) {
        RCLCPP_FATAL(rclcpp::get_logger("body_crop"), "%s", error.what());
        result = 1;
    }
    rclcpp::shutdown();
    return result;
}
