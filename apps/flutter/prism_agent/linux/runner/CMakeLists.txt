cmake_minimum_required(VERSION 3.13)
project(runner LANGUAGES CXX)

# Define the application target. To change its name, change BINARY_NAME in the
# top-level CMakeLists.txt, not the value here, or `flutter run` will no longer
# work.
#
# Any new source files that you add to the application should be added here.
add_executable(${BINARY_NAME}
  "main.cc"
  "my_application.cc"
  "prism_native_platform.cc"
  "prism_hotkey.cc"
  "${FLUTTER_MANAGED_DIR}/generated_plugin_registrant.cc"
)

# Apply the standard set of build settings. This can be removed for applications
# that need different build settings.
apply_standard_settings(${BINARY_NAME})

# Add preprocessor definitions for the application ID.
add_definitions(-DAPPLICATION_ID="${APPLICATION_ID}")

# Add dependency libraries. Add any application-specific dependencies here.
target_link_libraries(${BINARY_NAME} PRIVATE flutter)
target_link_libraries(${BINARY_NAME} PRIVATE PkgConfig::GTK)

# `prism_hotkey.cc` grabs Ctrl+Alt+P with XGrabKey. GTK 3.24 no longer puts
# X11 on its own link line, so the runner asks for it by name; libX11 is
# already a dependency of every X11-capable GTK install.
pkg_check_modules(X11 REQUIRED IMPORTED_TARGET x11)
target_link_libraries(${BINARY_NAME} PRIVATE PkgConfig::X11)

# Window icon, once. `flutter build linux` does not copy this, so both the
# intermediate runner copy (used by `flutter run`) and the release bundle get it
# by explicit install: the executable finds `app_icon.png` beside itself.
set(PRISM_ICON_SOURCE "${CMAKE_CURRENT_SOURCE_DIR}/../assets/app_icon.png")
add_custom_command(TARGET ${BINARY_NAME} POST_BUILD
  COMMAND ${CMAKE_COMMAND} -E copy_if_different
          "${PRISM_ICON_SOURCE}"
          "$<TARGET_FILE_DIR:${BINARY_NAME}>/app_icon.png"
  COMMENT "Copying Prism window icon"
)
# A RELATIVE destination: CMake expands `${CMAKE_INSTALL_PREFIX}` in this
# argument at configure time (it is empty there), so the absolute form became
# `/usr/local` and `ninja install` tried to write outside the build tree.
install(FILES "${PRISM_ICON_SOURCE}"
  DESTINATION "."
  RENAME "app_icon.png"
)

target_include_directories(${BINARY_NAME} PRIVATE "${CMAKE_SOURCE_DIR}")
