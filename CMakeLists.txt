cmake_minimum_required(VERSION 3.20)
project(nvlcore VERSION 1.0.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)

if(MSVC)
  add_compile_options(/W4 /permissive- /EHsc)
else()
  add_compile_options(-Wall -Wextra -Wpedantic)
endif()

# ---- core library: Black-76 / Black-Scholes, Greeks, implied vol (no Python dependency) ----
add_library(nvlcore STATIC cpp/src/black.cpp)
target_include_directories(nvlcore PUBLIC ${CMAKE_CURRENT_SOURCE_DIR}/cpp/include)

# ---- Python extension nifty_vol_lab.pricing._core (built by scikit-build-core) --------------
if(SKBUILD)
  set(PYBIND11_FINDPYTHON ON)
  find_package(pybind11 CONFIG REQUIRED)
  pybind11_add_module(_core cpp/bindings.cpp)
  target_link_libraries(_core PRIVATE nvlcore)
  install(TARGETS _core LIBRARY DESTINATION nifty_vol_lab/pricing
                        RUNTIME DESTINATION nifty_vol_lab/pricing)
endif()

# ---- C++ unit tests (CTest) ----------------------------------------------------------------
option(NVLCORE_BUILD_TESTS "Build C++ unit tests" OFF)
if(NVLCORE_BUILD_TESTS)
  enable_testing()
  add_executable(test_black cpp/tests/test_black.cpp)
  target_link_libraries(test_black PRIVATE nvlcore)
  add_test(NAME black76_suite COMMAND test_black)
endif()
