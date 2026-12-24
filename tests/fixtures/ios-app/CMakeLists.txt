# Exercises cpp-build.yml's ios-sdk input: a UIKit app, C++ and Objective-C++,
# built unsigned through actions/apple's toolchain file.
cmake_minimum_required(VERSION 3.16)
project(IosFixture VERSION 1.0.0 LANGUAGES CXX OBJCXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_OBJCXX_STANDARD 17)

add_executable(Fixture main.mm)
target_compile_options(Fixture PRIVATE -fobjc-arc)
target_link_libraries(Fixture PRIVATE "-framework UIKit" "-framework Foundation")
set_target_properties(Fixture PROPERTIES
  MACOSX_BUNDLE_GUI_IDENTIFIER org.workflows.fixture
  MACOSX_BUNDLE_BUNDLE_VERSION 1
  MACOSX_BUNDLE_SHORT_VERSION_STRING 1.0.0)
