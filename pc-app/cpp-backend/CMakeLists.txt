cmake_minimum_required(VERSION 3.16)
project(oscap_backend VERSION 0.6.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

if(NOT CMAKE_BUILD_TYPE)
    set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

find_package(Threads REQUIRED)

set(OSCAP_CORE_SOURCES
    oscap_core.cpp
)

if(WIN32)
    list(APPEND OSCAP_CORE_SOURCES
        platform/win/dxgi_downscaler.cpp
        platform/win/serial_port.cpp
    )
else()
    option(OSCAP_ENABLE_WAYLAND "Enable Wayland xdg-desktop-portal + PipeWire capture backend" ON)

    find_package(PkgConfig REQUIRED)
    pkg_check_modules(X11_DEPS REQUIRED x11 xext xrandr)

    list(APPEND OSCAP_CORE_SOURCES
        platform/linux/linux_capture.cpp
        platform/linux/linux_serial.cpp
        platform/linux/x11_xshm.cpp
        platform/linux/wayland_pw.cpp
    )

    if(OSCAP_ENABLE_WAYLAND)
        pkg_check_modules(PIPEWIRE REQUIRED libpipewire-0.3)
        pkg_check_modules(GIO REQUIRED gio-2.0 gio-unix-2.0)
    endif()
endif()

# --- 1. Shared Library: oscap_core.dll (Windows) / liboscap_core.so (Linux) ---
add_library(oscap_core SHARED ${OSCAP_CORE_SOURCES})

target_include_directories(oscap_core PUBLIC
    ${CMAKE_CURRENT_SOURCE_DIR}
)
target_compile_definitions(oscap_core PRIVATE OSCAP_BUILD_DLL)

if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
    target_compile_options(oscap_core PRIVATE -O3 -Wall -Wextra)
endif()

if(WIN32)
    set_target_properties(oscap_core PROPERTIES PREFIX "")
    target_link_libraries(oscap_core PRIVATE
        Threads::Threads
        d3d11
        dxgi
        d3dcompiler
        winmm
        psapi
    )
    if(MINGW)
        target_link_options(oscap_core PRIVATE -static)
    endif()
else()
    target_include_directories(oscap_core SYSTEM PRIVATE
        ${X11_DEPS_INCLUDE_DIRS}
    )
    target_link_directories(oscap_core PRIVATE
        ${X11_DEPS_LIBRARY_DIRS}
    )
    target_link_libraries(oscap_core PRIVATE
        Threads::Threads
        ${X11_DEPS_LIBRARIES}
    )

    if(OSCAP_ENABLE_WAYLAND)
        target_compile_definitions(oscap_core PRIVATE OSCAP_HAVE_PIPEWIRE=1)
        target_include_directories(oscap_core SYSTEM PRIVATE
            ${PIPEWIRE_INCLUDE_DIRS}
            ${GIO_INCLUDE_DIRS}
        )
        target_link_directories(oscap_core PRIVATE
            ${PIPEWIRE_LIBRARY_DIRS}
            ${GIO_LIBRARY_DIRS}
        )
        target_link_libraries(oscap_core PRIVATE
            ${PIPEWIRE_LIBRARIES}
            ${GIO_LIBRARIES}
        )
    endif()
endif()

# Automatically copy built shared library into pc-app/ so engine.py / visualizer_gui.py finds it immediately
add_custom_command(TARGET oscap_core POST_BUILD
    COMMAND ${CMAKE_COMMAND} -E copy_if_different
        $<TARGET_FILE:oscap_core>
        "${CMAKE_CURRENT_SOURCE_DIR}/../$<TARGET_FILE_NAME:oscap_core>"
    COMMENT "Copying $<TARGET_FILE_NAME:oscap_core> to pc-app/"
)

# --- 2. Standalone CLI Benchmark & Test Runner: oscap_cli ---
add_executable(oscap_cli loop/main_cli.cpp)
target_link_libraries(oscap_cli PRIVATE oscap_core Threads::Threads)

if(WIN32 AND MINGW)
    target_link_options(oscap_cli PRIVATE -static)
elseif(NOT WIN32)
    set_target_properties(oscap_cli PROPERTIES
        BUILD_RPATH "$ORIGIN;$ORIGIN/../.."
        INSTALL_RPATH "$ORIGIN"
    )
endif()

# --- 3. Windows System-Tray Background Service: oscap_daemon.exe ---
if(WIN32)
    add_executable(oscap_daemon WIN32 oscap_daemon.cpp)
    target_link_libraries(oscap_daemon PRIVATE oscap_core shell32 advapi32)
    if(MINGW)
        target_link_options(oscap_daemon PRIVATE -static)
    endif()
    add_custom_command(TARGET oscap_daemon POST_BUILD
        COMMAND ${CMAKE_COMMAND} -E copy_if_different
            $<TARGET_FILE:oscap_daemon>
            "${CMAKE_CURRENT_SOURCE_DIR}/../$<TARGET_FILE_NAME:oscap_daemon>"
        COMMENT "Copying oscap_daemon.exe to pc-app/"
    )
endif()
