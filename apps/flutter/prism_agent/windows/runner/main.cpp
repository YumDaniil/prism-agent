#include <flutter/dart_project.h>
#include <flutter/flutter_view_controller.h>
#include <windows.h>

#include <algorithm>

#include "flutter_window.h"
#include "utils.h"

namespace {

// The reference opens at 1180 × 760 with a 980 × 620 floor (`App.swift:189–
// 190`), the same numbers the macOS and Linux runners use. Sizes passed to
// `Win32Window::Create` are logical pixels; a display too small for the
// default would otherwise put the title bar off-screen, so it is clamped to
// the monitor's work area.
Win32Window::Size DefaultWindowSize(unsigned int monitor_width,
                                    unsigned int monitor_height) {
  constexpr unsigned int kWidth = 1180;
  constexpr unsigned int kHeight = 760;
  // Leave the taskbar and a margin: the work area already excludes the
  // taskbar, and shrinking by 32 keeps the title bar reachable.
  const unsigned int width =
      monitor_width > kWidth ? std::min(monitor_width - 32, kWidth) : kWidth;
  const unsigned int height = monitor_height > kHeight
                                  ? std::min(monitor_height - 32, kHeight)
                                  : kHeight;
  return Win32Window::Size(width, height);
}

}  // namespace

int APIENTRY wWinMain(_In_ HINSTANCE instance, _In_opt_ HINSTANCE prev,
                      _In_ wchar_t *command_line, _In_ int show_command) {
  // Attach to console when present (e.g., 'flutter run') or create a
  // new console when running with a debugger.
  if (!::AttachConsole(ATTACH_PARENT_PROCESS) && ::IsDebuggerPresent()) {
    CreateAndAttachConsole();
  }

  // Initialize COM, so that it is available for use in the library and/or
  // plugins. `prism/files` needs it for `IFileOpenDialog`.
  ::CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);

  flutter::DartProject project(L"data");

  std::vector<std::string> command_line_arguments =
      GetCommandLineArguments();

  project.set_dart_entrypoint_arguments(std::move(command_line_arguments));

  // The monitor the window opens on decides its size, so a small display
  // gets a window it can show instead of one larger than the screen.
  MONITORINFO monitor_info{};
  monitor_info.cbSize = sizeof(monitor_info);
  const POINT cursor_point = []() {
    POINT point{0, 0};
    ::GetCursorPos(&point);
    return point;
  }();
  unsigned int monitor_width = 0;
  unsigned int monitor_height = 0;
  if (::GetMonitorInfo(::MonitorFromPoint(cursor_point,
                                          MONITOR_DEFAULTTONEAREST),
                       &monitor_info)) {
    monitor_width = static_cast<unsigned int>(
        (monitor_info.rcWork.right - monitor_info.rcWork.left));
    monitor_height = static_cast<unsigned int>(
        (monitor_info.rcWork.bottom - monitor_info.rcWork.top));
  }
  const Win32Window::Size size = DefaultWindowSize(monitor_width,
                                                   monitor_height);

  FlutterWindow window(project);
  // Origin (0, 0) and `Centered(true)`: `Win32Window::Create` centres the
  // frame on the work area of the monitor the origin falls on.
  constexpr Win32Window::Point origin(0, 0);
  if (!window.Create(L"Prism Agent 0.1.11.11 (build 317)", origin, size,
                     true)) {
    return EXIT_FAILURE;
  }
  window.SetQuitOnClose(true);

  ::MSG msg;
  while (::GetMessage(&msg, nullptr, 0, 0)) {
    ::TranslateMessage(&msg);
    ::DispatchMessage(&msg);
  }

  ::CoUninitialize();
  return EXIT_SUCCESS;
}
