#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <stdexcept>

namespace odometry_adapter {
using Vector3 = std::array<double, 3>;
using Quaternion = std::array<double, 4>;  // x, y, z, w
using Matrix3 = std::array<double, 9>;
using Matrix6 = std::array<double, 36>;
using Twist = std::array<double, 6>;
struct Pose { Vector3 position; Quaternion orientation; };
struct Odometry { Pose pose; Twist twist; Matrix6 pose_covariance, twist_covariance; };

template<class Values> void require_finite(const Values& values) {
    for (const auto value : values)
        if (!std::isfinite(value)) throw std::invalid_argument("Non-finite odometry or mount value");
}

inline Quaternion unit(Quaternion q) {
    require_finite(q);
    double norm = 0;
    for (double value : q) norm += value * value;
    if (std::abs(norm - 1.0) > 0.01) throw std::invalid_argument("Quaternion must be unit length");
    for (double& value : q) value /= std::sqrt(norm);
    return q;
}

inline Quaternion multiply(const Quaternion& a, const Quaternion& b) {
    return {a[3]*b[0]+a[0]*b[3]+a[1]*b[2]-a[2]*b[1],
            a[3]*b[1]-a[0]*b[2]+a[1]*b[3]+a[2]*b[0],
            a[3]*b[2]+a[0]*b[1]-a[1]*b[0]+a[2]*b[3],
            a[3]*b[3]-a[0]*b[0]-a[1]*b[1]-a[2]*b[2]};
}

inline Matrix3 rotation(const Quaternion& input) {
    const auto q = unit(input);
    const double x=q[0], y=q[1], z=q[2], w=q[3];
    return {1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w),
            2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w),
            2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)};
}

inline Quaternion quaternion(const Matrix3& r) {
    require_finite(r);
    for (int a=0; a<3; ++a) for (int b=0; b<3; ++b) {
        double product = 0;
        for (int k=0; k<3; ++k) product += r[k*3+a]*r[k*3+b];
        if (std::abs(product - (a==b ? 1.0 : 0.0)) > 1e-3)
            throw std::invalid_argument("Extrinsic rotation must be orthonormal");
    }
    const double determinant = r[0]*(r[4]*r[8]-r[5]*r[7])-r[1]*(r[3]*r[8]-r[5]*r[6])+r[2]*(r[3]*r[7]-r[4]*r[6]);
    if (std::abs(determinant-1) > 1e-3) throw std::invalid_argument("Extrinsic rotation must be proper");
    Quaternion q{};
    const double trace = r[0]+r[4]+r[8];
    if (trace > 0) {
        const double s=2*std::sqrt(trace+1);
        q={(r[7]-r[5])/s, (r[2]-r[6])/s, (r[3]-r[1])/s, s/4};
    } else {
        int i=0;
        if (r[4]>r[0]) i=1;
        if (r[8]>r[i*3+i]) i=2;
        const int j=(i+1)%3, k=(i+2)%3;
        const double s=2*std::sqrt(1+r[i*3+i]-r[j*3+j]-r[k*3+k]);
        q[i]=s/4; q[j]=(r[j*3+i]+r[i*3+j])/s; q[k]=(r[k*3+i]+r[i*3+k])/s;
        q[3]=(r[k*3+j]-r[j*3+k])/s;
    }
    return unit(q);
}

inline Vector3 rotate(const Matrix3& r, const Vector3& v) {
    Vector3 result{};
    for (int a=0; a<3; ++a) for (int b=0; b<3; ++b) result[a]+=r[a*3+b]*v[b];
    return result;
}
inline Pose compose(const Pose& a, const Pose& b) {
    require_finite(a.position); require_finite(b.position);
    auto p=rotate(rotation(a.orientation), b.position);
    for (int i=0; i<3; ++i) p[i]+=a.position[i];
    return {p, unit(multiply(unit(a.orientation), unit(b.orientation)))};
}
inline Pose inverse(const Pose& pose) {
    const auto q=unit(pose.orientation);
    const Quaternion inv{-q[0],-q[1],-q[2],q[3]};
    require_finite(pose.position);
    auto p=rotate(rotation(inv), pose.position);
    for (double& value:p) value=-value;
    return {p,inv};
}
inline Matrix3 skew(const Vector3& v) { return {0,-v[2],v[1],v[2],0,-v[0],-v[1],v[0],0}; }

inline void validate_covariance(const Matrix6& p) {
    require_finite(p);
    for (int a=0; a<6; ++a) {
        if (p[a*6+a]<0) throw std::invalid_argument("Negative covariance diagonal");
        for (int b=0; b<6; ++b)
            if (std::abs(p[a*6+b]-p[b*6+a]) > 1e-6*std::max({1.0,std::abs(p[a*6+b]),std::abs(p[b*6+a])}))
                throw std::invalid_argument("Covariance must be symmetric");
    }
}
inline Matrix6 project(const Matrix6& j, const Matrix6& p) {
    Matrix6 temp{}, result{};
    for (int a=0; a<6; ++a) for (int b=0; b<6; ++b) for (int k=0; k<6; ++k)
        temp[a*6+b]+=j[a*6+k]*p[k*6+b];
    for (int a=0; a<6; ++a) for (int b=0; b<6; ++b) for (int k=0; k<6; ++k)
        result[a*6+b]+=temp[a*6+k]*j[b*6+k];
    return result;
}

inline Odometry to_base(const Odometry& sensor, const Pose& base_to_sensor) {
    require_finite(sensor.twist);
    validate_covariance(sensor.pose_covariance); validate_covariance(sensor.twist_covariance);
    const auto sensor_to_base=inverse(base_to_sensor);
    Odometry result{};
    result.pose=compose(sensor.pose,sensor_to_base);
    const auto lever_world=rotate(rotation(sensor.pose.orientation),sensor_to_base.position);
    const auto cross_world=skew(lever_world), cross_sensor=skew(sensor_to_base.position);
    const auto r=rotation(base_to_sensor.orientation);
    Matrix6 jp{}, jt{};
    for (int a=0; a<6; ++a) jp[a*6+a]=1;
    for (int a=0; a<3; ++a) for (int b=0; b<3; ++b) {
        jp[a*6+b+3]=-cross_world[a*3+b];
        jt[a*6+b]=r[a*3+b]; jt[(a+3)*6+b+3]=r[a*3+b];
        for (int k=0; k<3; ++k) jt[a*6+b+3]-=r[a*3+k]*cross_sensor[k*3+b];
    }
    for (int a=0; a<6; ++a) for (int b=0; b<6; ++b) result.twist[a]+=jt[a*6+b]*sensor.twist[b];
    result.pose_covariance=project(jp,sensor.pose_covariance);
    result.twist_covariance=project(jt,sensor.twist_covariance);
    require_finite(result.pose.position); require_finite(result.twist);
    require_finite(result.pose_covariance); require_finite(result.twist_covariance);
    return result;
}
}  // namespace odometry_adapter
