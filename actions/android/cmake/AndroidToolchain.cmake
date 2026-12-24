# Builds for the ABI and API level actions/android was given, with the NDK's own
# toolchain file. The action exports this file as ANDROID_TOOLCHAIN_FILE:
#
#   cmake -B build -DCMAKE_TOOLCHAIN_FILE="$ANDROID_TOOLCHAIN_FILE"
#
# The NDK's file reads only CMake variables, and builds for armeabi-v7a when they
# are missing, so a forgotten -D would pass as the wrong ABI. This one takes them
# from ANDROID_NDK_HOME, ANDROID_ABI and ANDROID_PLATFORM, and a -D still wins.
foreach(_android_name ANDROID_ABI ANDROID_PLATFORM)
  if(NOT ${_android_name})
    if("$ENV{${_android_name}}" STREQUAL "")
      message(FATAL_ERROR "${_android_name} is neither set nor in the environment")
    endif()
    set(${_android_name} "$ENV{${_android_name}}")
  endif()
endforeach()
# 16 KB pages, which Android 15 devices may have and Google Play requires; NDK
# 28 and newer do it unasked.
if(NOT DEFINED ANDROID_SUPPORT_FLEXIBLE_PAGE_SIZES)
  set(ANDROID_SUPPORT_FLEXIBLE_PAGE_SIZES ON)
endif()
include("$ENV{ANDROID_NDK_HOME}/build/cmake/android.toolchain.cmake")
