# Exercises cpp-build.yml's android-abi input: a NativeActivity library built by
# the NDK through actions/android's toolchain file, with the shared libc++, for
# ci-apk to package.
cmake_minimum_required(VERSION 3.13)
project(AndroidFixture VERSION 1.0.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

add_library(fixture SHARED main.cpp)
target_link_libraries(fixture PRIVATE android log)
