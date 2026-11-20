#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>

namespace fast_lio {

// PointField numeric IDs match sensor_msgs; decoding itself has no ROS/PCL dependency.
struct CloudField { std::string name; std::uint32_t offset; std::uint8_t type; std::uint32_t count; };
struct CloudView {
    const std::uint8_t* data;
    std::size_t size;
    std::uint32_t width, height, point_step, row_step;
    bool big_endian;
};
struct Mid360Options {
    int scan_lines = 4, point_filter_num = 1, time_unit = 3;
    double blind = 0.5, max_scan_duration = 1.0;
    bool timestamp_is_absolute = true;
};
struct TimedPoint { float x, y, z, intensity, offset_ms; };
struct DecodedCloud { std::vector<TimedPoint> points; double duration_ms = 0; };

inline std::uint32_t cloud_field(const std::vector<CloudField>& fields,
                                     const std::string& name, std::uint8_t type,
                                     std::size_t bytes, std::uint32_t point_step) {
    const auto found = std::find_if(fields.begin(), fields.end(), [&](const auto& f) { return f.name == name; });
    if (found == fields.end() || found->type != type || found->count != 1 ||
        found->offset > point_step || bytes > point_step - found->offset) {
        throw std::invalid_argument("Missing or invalid MID360 field: " + name);
    }
    return found->offset;
}

template<class T>
T cloud_scalar(const std::uint8_t* bytes, bool big_endian) {
    std::uint8_t storage[sizeof(T)];
    std::memcpy(storage, bytes, sizeof(T));  // Livox's timestamp may be unaligned at byte 18.
    const std::uint16_t one = 1;
    const bool host_big = *reinterpret_cast<const std::uint8_t*>(&one) == 0;
    if (host_big != big_endian) std::reverse(storage, storage + sizeof(T));
    T value;
    std::memcpy(&value, storage, sizeof(T));
    return value;
}

inline double point_offset_ms(double timestamp, std::int64_t header_ns,
                              const Mid360Options& options) {
    static constexpr long double unit_ns[]{1.0e9L, 1.0e6L, 1.0e3L, 1.0L};
    if (options.time_unit < 0 || options.time_unit > 3 || !std::isfinite(timestamp)) {
        throw std::invalid_argument("Invalid MID360 timestamp or timestamp_unit");
    }
    long double offset = static_cast<long double>(timestamp) * unit_ns[options.time_unit];
    if (options.timestamp_is_absolute) offset -= header_ns;
    // FLOAT64 absolute nanoseconds lose sub-microsecond precision near the Unix epoch.
    if (options.timestamp_is_absolute && offset < 0 && offset >= -1000) offset = 0;
    if (offset < 0 || offset > static_cast<long double>(options.max_scan_duration) * 1.0e9L) {
        throw std::invalid_argument("MID360 point time is outside the scan; check units and absolute/relative mode");
    }
    return static_cast<double>(offset * 1.0e-6L);
}

inline DecodedCloud read_mid360(const CloudView& cloud, const std::vector<CloudField>& fields,
                               std::int64_t header_ns, const Mid360Options& options) {
    if (options.scan_lines < 1 || options.scan_lines > 128 || options.point_filter_num < 1 ||
        options.time_unit < 0 || options.time_unit > 3 || header_ns < 0 ||
        !std::isfinite(options.blind) || options.blind < 0 ||
        !std::isfinite(options.max_scan_duration) || options.max_scan_duration <= 0) {
        throw std::invalid_argument("Invalid MID360 preprocessing options");
    }
    DecodedCloud result;
    if (cloud.width == 0 || cloud.height == 0) return result;
    const std::uint64_t row_bytes = static_cast<std::uint64_t>(cloud.width) * cloud.point_step;
    const std::uint64_t required = static_cast<std::uint64_t>(cloud.height - 1) * cloud.row_step + row_bytes;
    if (!cloud.data || cloud.point_step == 0 || row_bytes > cloud.row_step || required > cloud.size) {
        throw std::invalid_argument("Truncated or inconsistent MID360 PointCloud2 layout");
    }
    const auto x = cloud_field(fields, "x", 7, 4, cloud.point_step);
    const auto y = cloud_field(fields, "y", 7, 4, cloud.point_step);
    const auto z = cloud_field(fields, "z", 7, 4, cloud.point_step);
    const bool has_intensity = std::any_of(fields.begin(), fields.end(), [](const auto& f) { return f.name == "intensity"; });
    const auto intensity = cloud_field(fields, has_intensity ? "intensity" : "reflectivity", 7, 4, cloud.point_step);
    const auto tag = cloud_field(fields, "tag", 2, 1, cloud.point_step);
    const auto line = cloud_field(fields, "line", 2, 1, cloud.point_step);
    const auto time = cloud_field(fields, "timestamp", 8, 8, cloud.point_step);
    const std::uint64_t count = static_cast<std::uint64_t>(cloud.width) * cloud.height;
    if (count > result.points.max_size()) throw std::invalid_argument("MID360 cloud is too large");
    result.points.reserve(static_cast<std::size_t>(count / options.point_filter_num + 1));
    std::size_t valid = 0;
    for (std::uint32_t row = 0; row < cloud.height; ++row) {
        for (std::uint32_t col = 0; col < cloud.width; ++col) {
            const auto* p = cloud.data + static_cast<std::size_t>(row) * cloud.row_step +
                            static_cast<std::size_t>(col) * cloud.point_step;
            const double offset_ms = point_offset_ms(cloud_scalar<double>(p + time, cloud.big_endian), header_ns, options);
            result.duration_ms = std::max(result.duration_ms, offset_ms);
            TimedPoint point{cloud_scalar<float>(p + x, cloud.big_endian),
                             cloud_scalar<float>(p + y, cloud.big_endian),
                             cloud_scalar<float>(p + z, cloud.big_endian),
                             cloud_scalar<float>(p + intensity, cloud.big_endian),
                             static_cast<float>(offset_ms)};
            const auto tag_value = p[tag] & 0x30;
            if (p[line] >= options.scan_lines || (tag_value != 0 && tag_value != 0x10) ||
                !std::isfinite(point.x) || !std::isfinite(point.y) || !std::isfinite(point.z) ||
                !std::isfinite(point.intensity) ||
                static_cast<double>(point.x) * point.x + static_cast<double>(point.y) * point.y +
                static_cast<double>(point.z) * point.z <= options.blind * options.blind) continue;
            if (valid++ % options.point_filter_num == 0) result.points.push_back(point);
        }
    }
    if (!std::is_sorted(result.points.begin(), result.points.end(), [](const auto& a, const auto& b) { return a.offset_ms < b.offset_ms; })) {
        std::stable_sort(result.points.begin(), result.points.end(), [](const auto& a, const auto& b) { return a.offset_ms < b.offset_ms; });
    }
    return result;
}

}  // namespace fast_lio
