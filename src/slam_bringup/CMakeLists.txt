cmake_minimum_required(VERSION 3.8)
project(slam_bringup)

find_package(ament_cmake REQUIRED)
find_package(ament_cmake_python REQUIRED)
find_package(rclcpp REQUIRED)
find_package(nav_msgs REQUIRED)
find_package(sensor_msgs REQUIRED)
find_package(tf2 REQUIRED)
find_package(tf2_ros REQUIRED)

add_executable(body_crop_node src/body_crop_node.cpp)
target_compile_features(body_crop_node PRIVATE cxx_std_17)
ament_target_dependencies(body_crop_node rclcpp sensor_msgs tf2 tf2_ros)
add_executable(resume_scan_gate src/resume_scan_gate.cpp)
target_compile_features(resume_scan_gate PRIVATE cxx_std_17)
ament_target_dependencies(resume_scan_gate rclcpp nav_msgs sensor_msgs)
ament_python_install_package(${PROJECT_NAME})

install(TARGETS body_crop_node resume_scan_gate DESTINATION lib/${PROJECT_NAME})
install(DIRECTORY launch config rviz DESTINATION share/${PROJECT_NAME})
install(FILES README.md LICENSE DESTINATION share/${PROJECT_NAME})

if(BUILD_TESTING)
  find_package(ament_cmake_pytest REQUIRED)
  ament_add_pytest_test(launch_contract test/test_launch_contract.py)
endif()

ament_package()
