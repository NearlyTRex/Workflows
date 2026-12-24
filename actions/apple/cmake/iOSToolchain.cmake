# Builds for iOS with the runner's Xcode, unsigned. actions/apple exports this file
# as IOS_TOOLCHAIN_FILE, and IOS_SDK and IOS_DEPLOYMENT_TARGET, which it reads:
#
#   cmake -B build -G Ninja -DCMAKE_TOOLCHAIN_FILE="$IOS_TOOLCHAIN_FILE"
#
# CMake knows iOS itself, and makes each executable an .app; this only names the
# target. A -D of any of these still wins.
set(CMAKE_SYSTEM_NAME iOS)
set(CMAKE_SYSTEM_PROCESSOR arm64)
if(NOT CMAKE_OSX_SYSROOT)
  set(CMAKE_OSX_SYSROOT "$ENV{IOS_SDK}" CACHE STRING "iphoneos or iphonesimulator")
endif()
if(NOT CMAKE_OSX_DEPLOYMENT_TARGET)
  set(CMAKE_OSX_DEPLOYMENT_TARGET "$ENV{IOS_DEPLOYMENT_TARGET}" CACHE STRING "The oldest iOS")
endif()
if(NOT CMAKE_OSX_ARCHITECTURES)
  set(CMAKE_OSX_ARCHITECTURES arm64 CACHE STRING "Device and simulator are both arm64")
endif()
# Homebrew's libraries are macOS's, and find_package would offer them.
list(APPEND CMAKE_IGNORE_PREFIX_PATH /opt/homebrew /usr/local)
# For the Xcode generator, which otherwise wants a signing team.
set(CMAKE_XCODE_ATTRIBUTE_CODE_SIGNING_ALLOWED NO)
