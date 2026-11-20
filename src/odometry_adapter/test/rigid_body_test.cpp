#include "odometry_adapter/rigid_body.hpp"
#include <iostream>
#include <limits>

namespace oa=odometry_adapter;
int checks=0;
void near(double actual,double expected,double tolerance=1e-8) {
    ++checks;
    if (!std::isfinite(actual) || std::abs(actual-expected)>tolerance)
        throw std::runtime_error("Rigid-body regression failed: actual="+std::to_string(actual)+", expected="+std::to_string(expected));
}
template<class F> void rejects(F function) {
    ++checks;
    try { function(); } catch (const std::invalid_argument&) { return; }
    throw std::runtime_error("Invalid geometry was accepted");
}
int main() {
    try {
    const double s=std::sqrt(0.5);
    const oa::Pose identity{{0,0,0},{0,0,0,1}}, yaw{{0,0,0},{0,0,s,s}};
    oa::Odometry input{identity,{1,2,3,4,5,6},{},{}};
    for (int i=0;i<6;++i) input.pose_covariance[i*6+i]=input.twist_covariance[i*6+i]=i+1;
    auto out=oa::to_base(input,identity);
    for (int i=0;i<6;++i) near(out.twist[i],input.twist[i]);
    for (int i=0;i<36;++i) near(out.pose_covariance[i],input.pose_covariance[i]);
    out=oa::to_base(input,yaw);
    near(out.twist[0],-2); near(out.twist[1],1); near(out.twist[3],-5); near(out.twist[4],4);
    near(out.twist_covariance[0],2); near(out.twist_covariance[7],1);
    const oa::Pose mount{{1,0,0},{0,0,0,1}};
    input.twist={0,1,0,0,0,1};
    out=oa::to_base(input,mount);
    near(out.pose.position[0],-1); near(out.twist[1],0); near(out.twist[5],1);
    near(out.pose_covariance[7],8); near(out.pose_covariance[11],-6);
    near(out.twist_covariance[7],8); near(out.twist_covariance[11],-6);
    input.pose=yaw;
    out=oa::to_base(input,mount);
    near(out.pose.position[0],0); near(out.pose.position[1],-1);
    near(out.pose_covariance[0],7); near(out.pose_covariance[5],6);
    // A base-fixed point moves by delta_theta x lever; finite differences verify all columns.
    const oa::Pose general_mount{{0.12,-0.2,0.25},{s,0,0,s}};
    input.pose={{1,2,3},{0,0,s,s}};
    input.pose_covariance={};
    const auto centre=oa::to_base(input,general_mount);
    for (int axis=0;axis<3;++axis) {
        oa::Odometry uncertain=input;
        uncertain.pose_covariance[(axis+3)*6+axis+3]=1;
        const auto transformed=oa::to_base(uncertain,general_mount);
        auto perturbed=input;
        oa::Quaternion dq{0,0,0,std::cos(5e-7)}; dq[axis]=std::sin(5e-7);
        perturbed.pose.orientation=oa::multiply(dq,input.pose.orientation);
        const auto moved=oa::to_base(perturbed,general_mount);
        for (int row=0;row<3;++row)
            near(transformed.pose_covariance[row*6+axis+3],(moved.pose.position[row]-centre.pose.position[row])/1e-6,2e-7);
    }
    const auto derived=oa::compose({{0.12,0,0.25},{0,0,0,1}},oa::inverse({{-0.011,-0.02329,0.04412},{0,0,0,1}}));
    near(derived.position[0],0.131); near(derived.position[1],0.02329); near(derived.position[2],0.20588);
    for (const auto& pose:{identity,yaw,general_mount,oa::Pose{{0,0,0},{1,0,0,0}}}) {
        const auto restored=oa::rotation(oa::quaternion(oa::rotation(pose.orientation)));
        const auto original=oa::rotation(pose.orientation);
        for (int i=0;i<9;++i) near(restored[i],original[i]);
        const auto roundtrip=oa::compose(pose,oa::inverse(pose));
        for (double value:roundtrip.position) near(value,0);
    }
    rejects([]{oa::unit({0,0,0,0});});
    rejects([]{oa::quaternion({-1,0,0,0,1,0,0,0,1});});
    rejects([]{oa::quaternion({1,0.1,0,0,1,0,0,0,1});});
    input.pose_covariance[0]=-1; rejects([&]{oa::to_base(input,identity);});
    input.pose_covariance[0]=0; input.pose_covariance[1]=1; rejects([&]{oa::to_base(input,identity);});
    input.pose_covariance[1]=0; input.twist[0]=std::numeric_limits<double>::quiet_NaN(); rejects([&]{oa::to_base(input,identity);});
    std::cout<<"PASS: "<<checks<<" rigid-body assertions (including finite-difference covariance checks)\n";
    } catch (const std::exception& error) { std::cerr<<error.what()<<'\n'; return 1; }
}
