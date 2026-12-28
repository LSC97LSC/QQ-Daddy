cmake_minimum_required(VERSION 3.20)
project(PrismLiveIntegrationProbe LANGUAGES C CXX RC)
# The integration experiment exercises the very same executable shipped with the bridge.
add_subdirectory("${CMAKE_CURRENT_LIST_DIR}/../bridge/worker" worker)
