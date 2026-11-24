cmake_minimum_required(VERSION 3.8)
project(navigation_config)
find_package(ament_cmake REQUIRED)
get_filename_component(TK27_SLAM_WORKSPACE_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/../.." ABSOLUTE)
ament_environment_hooks("${CMAKE_CURRENT_SOURCE_DIR}/env-hooks/workspace.dsv.in")
install(DIRECTORY config DESTINATION share/${PROJECT_NAME})
install(FILES LICENSE DESTINATION share/${PROJECT_NAME})
ament_package()

