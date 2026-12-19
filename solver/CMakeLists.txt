cmake_minimum_required(VERSION 3.16)
project(quietroom_solver LANGUAGES CXX)

find_package(deal.II 9.4 REQUIRED
  HINTS ${DEAL_II_DIR} $ENV{DEAL_II_DIR} /usr/share/cmake/deal.II
)
deal_ii_initialize_cached_variables()

find_package(nlohmann_json REQUIRED)

add_executable(quietroom_solver src/main.cc)
deal_ii_setup_target(quietroom_solver)
target_link_libraries(quietroom_solver nlohmann_json::nlohmann_json)
