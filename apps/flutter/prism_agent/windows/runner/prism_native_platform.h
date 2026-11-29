#ifndef RUNNER_PRISM_NATIVE_PLATFORM_H_
#define RUNNER_PRISM_NATIVE_PLATFORM_H_

#include <flutter/binary_messenger.h>
#include <flutter/encodable_value.h>
#include <flutter/method_call.h>
#include <flutter/method_channel.h>
#include <flutter/method_result.h>
#include <windows.h>

#include <cstdint>
#include <memory>
#include <mutex>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include "prism_hotkey.h"

namespace prism {

using flutter::EncodableValue;

/// One chosen file, in the shape both other runners send:
/// `{path, name, size, mime_type}`.
struct PickedFile {
  std::string path;
  std::string name;
  int64_t size = 0;
  std::string mime_type;
};

/// The native half of the three MethodChannels the Dart client talks to.
///
/// Mirrors `macos/Runner/MainFlutterWindow.swift` and
/// `linux/runner/prism_native_platform.cc`:
///   * `prism/files`  — `pickFiles` → list of `{path, name, size, mime_type}`,
///                      `pickDirectory` → the chosen absolute path or null;
///   * `prism/system` — `openFeedbackEmail(url)` and `closeWindow`;
///   * `prism/hotkey` — `RegisterHotKey`, owned by `PrismHotKeyCenter`.
class PrismNativePlatform {
 public:
  /// Registers all three channels on `messenger` — the window's Flutter
  /// engine, the same messenger the Dart isolate uses. Must be constructed on
  /// the UI thread: it creates a message-only window for the hotkey.
  PrismNativePlatform(flutter::BinaryMessenger* messenger, HWND window);
  ~PrismNativePlatform();

  PrismNativePlatform(const PrismNativePlatform&) = delete;
  PrismNativePlatform& operator=(const PrismNativePlatform&) = delete;

  /// Collects the `WM_HOTKEY` message for the registered chord. Called from
  /// `FlutterWindow::MessageHandler` on the UI thread; returns true when the
  /// message belonged to Prism's shortcut.
  bool HandleWindowMessage(HWND hwnd, UINT message, WPARAM wparam,
                           LPARAM lparam);

  /// Releases the chord and the channels. Safe to call more than once; the
  /// destructor calls it too, so a closed window never leaves a stale
  /// registration that only the process exit could clear.
  void Release();

 private:
  void HandleFilesCall(
      const flutter::MethodCall<EncodableValue>& call,
      std::unique_ptr<flutter::MethodResult<EncodableValue>> result);
  void HandleSystemCall(
      const flutter::MethodCall<EncodableValue>& call,
      std::unique_ptr<flutter::MethodResult<EncodableValue>> result);

  /// The one dialog implementation: `folder` picks a folder
  /// (`FOS_PICKFOLDERS`), otherwise files (`FOS_ALLOWMULTISELECT`). Blocks
  /// the UI thread while the shell dialog is up.
  void PresentPicker(bool folder,
                     std::unique_ptr<flutter::MethodResult<EncodableValue>>
                         result);

  HWND window_ = nullptr;
  std::unique_ptr<flutter::MethodChannel<EncodableValue>> files_channel_;
  std::unique_ptr<flutter::MethodChannel<EncodableValue>> system_channel_;
  std::unique_ptr<PrismHotKeyCenter> hotkey_;

  std::mutex pick_mutex_;
  bool pick_open_ = false;
  bool released_ = false;
};

/// `mailto:` through the default handler (`ShellExecuteW`). Returns false and
/// fills `error` when the shell refused to start the handler.
bool OpenFeedbackEmail(const std::wstring& url, std::string* error);

/// Maps a selection extension to the same MIME table the Linux runner uses,
/// so `Attachments` shows identical types on every desktop.
std::string MimeTypeFor(const std::string& path);

/// File-system metadata for one absolute path; returns false when the file
/// vanished between the dialog and the read (it is then never reported).
bool ReadPickedFile(const std::wstring& path, PickedFile* out);

std::wstring Utf8ToWide(const std::string& text);
std::string WideToUtf8(const std::wstring& text);
std::string BaseName(const std::string& path);

}  // namespace prism

#endif  // RUNNER_PRISM_NATIVE_PLATFORM_H_
