cmake_minimum_required(VERSION 3.16)
project(fast_lio)

if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)

find_package(ament_cmake REQUIRED)
find_package(rclcpp REQUIRED)
find_package(geometry_msgs REQUIRED)
find_package(nav_msgs REQUIRED)
find_package(sensor_msgs REQUIRED)
find_package(std_msgs REQUIRED)
find_package(std_srvs REQUIRED)
find_package(visualization_msgs REQUIRED)
find_package(tf2_ros REQUIRED)
find_package(pcl_ros REQUIRED)
find_package(pcl_conversions REQUIRED)
find_package(livox_ros_driver2 REQUIRED)
find_package(rosidl_default_generators REQUIRED)

set(dependencies
  rclcpp
  geometry_msgs
  nav_msgs
  sensor_msgs
  std_msgs
  std_srvs
  visualization_msgs
  tf2_ros
  pcl_ros
  pcl_conversions
  livox_ros_driver2
)

find_package(Eigen3 REQUIRED)
find_package(PCL REQUIRED COMPONENTS common io)
find_package(OpenMP REQUIRED COMPONENTS CXX)
find_package(Threads REQUIRED)

rosidl_generate_interfaces(${PROJECT_NAME}
  "msg/Pose6D.msg"
)
ament_export_dependencies(rosidl_default_runtime)

add_executable(fastlio_mapping
  src/laserMapping.cpp
  src/preprocess.cpp
  include/ikd-Tree/ikd_Tree.cpp
)
target_include_directories(fastlio_mapping PRIVATE
  include
  ${PCL_INCLUDE_DIRS}
)
target_compile_options(fastlio_mapping PRIVATE -O3 -fexceptions)

# Preserve the old CPU-dependent parallelism baseline.
if(CMAKE_SYSTEM_PROCESSOR MATCHES "(x86)|(X86)|(amd64)|(AMD64)")
  include(ProcessorCount)
  ProcessorCount(N)
  if(N GREATER 4)
    target_compile_definitions(fastlio_mapping PRIVATE MP_EN MP_PROC_NUM=3)
  elseif(N GREATER 3)
    target_compile_definitions(fastlio_mapping PRIVATE MP_EN MP_PROC_NUM=2)
  else()
    target_compile_definitions(fastlio_mapping PRIVATE MP_PROC_NUM=1)
  endif()
else()
  target_compile_definitions(fastlio_mapping PRIVATE MP_PROC_NUM=1)
endif()

rosidl_get_typesupport_target(cpp_typesupport_target
  ${PROJECT_NAME} "rosidl_typesupport_cpp")
target_link_libraries(fastlio_mapping
  ${PCL_LIBRARIES}
  Eigen3::Eigen
  OpenMP::OpenMP_CXX
  Threads::Threads
  ${cpp_typesupport_target}
)
ament_target_dependencies(fastlio_mapping ${dependencies})

install(TARGETS fastlio_mapping DESTINATION lib/${PROJECT_NAME})
install(DIRECTORY config launch rviz DESTINATION share/${PROJECT_NAME})
install(FILES README.md LICENSE DESTINATION share/${PROJECT_NAME})

include(CTest)
if(BUILD_TESTING)
  add_executable(fast_lio_runtime_test test/runtime_support_test.cpp)
  target_include_directories(fast_lio_runtime_test PRIVATE include)
  add_test(NAME fast_lio_runtime_test COMMAND fast_lio_runtime_test)
endif()

ament_package()
