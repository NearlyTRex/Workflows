# Exercises cpp-build.yml's classic-mac input: a C++ program built by Retro68's
# own toolchain files for 68k, PowerPC and Carbon, and made into an application,
# as MacBinary and on a disk image, by its add_application.
cmake_minimum_required(VERSION 3.13)
project(ClassicMacFixture VERSION 1.0.0 LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

add_application(Fixture main.cpp CREATOR WFLO)
