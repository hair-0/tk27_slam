#pragma once

#include <array>
#include <cmath>
#include <cstddef>
#include <deque>
#include <stdexcept>
#include <utility>

namespace fast_lio {

enum class PushResult { accepted, duplicate, backwards, dropped_oldest };

// One timestamp and its payload are always inserted/removed together.
template<class T>
class TimedBuffer {
public:
    struct Sample { double stamp; T value; };

    explicit TimedBuffer(std::size_t capacity) : capacity_(capacity) {
        if (capacity == 0) throw std::invalid_argument("Input buffer capacity must be positive");
    }

    PushResult push(double stamp, T value) {
        if (!std::isfinite(stamp) || stamp < 0) {
            throw std::invalid_argument("Input timestamp must be finite and nonnegative");
        }
        if (has_stamp_ && stamp < last_stamp_) return PushResult::backwards;
        if (has_stamp_ && stamp == last_stamp_) return PushResult::duplicate;
        const bool full = samples_.size() == capacity_;
        if (full) samples_.pop_front();
        samples_.push_back({stamp, std::move(value)});
        last_stamp_ = stamp;
        has_stamp_ = true;
        return full ? PushResult::dropped_oldest : PushResult::accepted;
    }

    bool empty() const { return samples_.empty(); }
    std::size_t size() const { return samples_.size(); }
    const Sample& front() const {
        if (empty()) throw std::logic_error("Cannot read an empty input buffer");
        return samples_.front();
    }
    Sample pop() {
        if (empty()) throw std::logic_error("Cannot pop an empty input buffer");
        Sample sample = std::move(samples_.front());
        samples_.pop_front();
        return sample;
    }
    void clear() { samples_.clear(); has_stamp_ = false; }

private:
    std::deque<Sample> samples_;
    std::size_t capacity_;
    double last_stamp_ = 0;
    bool has_stamp_ = false;
};

using Vec3 = std::array<double, 3>;
using Mat3 = std::array<double, 9>;
using Jacobian = std::array<double, 6 * 23>;

struct OdometryValues {
    Vec3 linear, angular;
    std::array<double, 36> pose_covariance, twist_covariance;
};

template<class Covariance>
std::array<double, 36> project_covariance(const Jacobian& j, const Covariance& p) {
    std::array<double, 36> result{};
    for (std::size_t r = 0; r < 6; ++r) {
        for (std::size_t c = 0; c < 6; ++c) {
            for (std::size_t a = 0; a < 23; ++a) {
                if (j[r * 23 + a] == 0) continue;
                for (std::size_t b = 0; b < 23; ++b) {
                    if (j[c * 23 + b] != 0) {
                        result[r * 6 + c] += j[r * 23 + a] * p(a, b) * j[c * 23 + b];
                    }
                }
            }
        }
    }
    return result;
}

// IKFoM: pos[0:3], right-local rot[3:6], vel[12:15], gyro bias[15:18].
// Pose is expressed in odom; twist is expressed in the IMU child frame.
template<class Covariance>
OdometryValues odometry_values(const Mat3& rotation, const Vec3& velocity,
                              const Vec3& gyro, const Vec3& bias,
                              const Vec3& gyro_noise, const Covariance& covariance) {
    OdometryValues result{};
    Jacobian pose{}, twist{};
    for (std::size_t r = 0; r < 3; ++r) {
        pose[r * 23 + r] = 1;
        twist[(r + 3) * 23 + r + 15] = -1;
        result.angular[r] = gyro[r] - bias[r];
        for (std::size_t c = 0; c < 3; ++c) {
            result.linear[r] += rotation[c * 3 + r] * velocity[c];
            pose[(r + 3) * 23 + c + 3] = rotation[r * 3 + c];
            twist[r * 23 + c + 12] = rotation[c * 3 + r];
        }
    }
    const auto& v = result.linear;
    const Mat3 skew{0, -v[2], v[1], v[2], 0, -v[0], -v[1], v[0], 0};
    for (std::size_t r = 0; r < 3; ++r) {
        for (std::size_t c = 0; c < 3; ++c) twist[r * 23 + c + 3] = skew[r * 3 + c];
    }
    result.pose_covariance = project_covariance(pose, covariance);
    result.twist_covariance = project_covariance(twist, covariance);
    for (std::size_t r = 0; r < 3; ++r) {
        result.twist_covariance[(r + 3) * 6 + r + 3] += gyro_noise[r];
    }
    return result;
}

}  // namespace fast_lio
