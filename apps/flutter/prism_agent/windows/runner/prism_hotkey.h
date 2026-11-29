#ifndef RUNNER_PRISM_HOTKEY_H_
#define RUNNER_PRISM_HOTKEY_H_

#include <flutter/binary_messenger.h>
#include <flutter/encodable_value.h>
#include <flutter/method_call.h>
#include <flutter/method_channel.h>
#include <flutter/method_result.h>
#include <windows.h>

#include <memory>
#include <mutex>
#include <string>

/// The one system-wide shortcut, through `RegisterHotKey`.
///
/// The same channel contract as the Carbon path on macOS and the `XGrabKey`
/// path on Linux: `register(spec)`, `unregister`, `status`, `beginCapture`,
/// `endCapture`, and a `focusComposer` call back to Dart when the chord fires.
///
/// `RegisterHotKey` is per-window and global to the session: the chord fires
/// while any application has focus. The UI thread may resolve the chord to
/// another window id, so the message is collected twice — in the message-only
/// window's procedure and in `FlutterWindow::MessageHandler` — and whichever
/// arrives first wins (see `HandleHotKey`).
class PrismHotKeyCenter {
 public:
  static constexpr int kHotKeyId = 0x5052;  // "PR"

  PrismHotKeyCenter(flutter::BinaryMessenger* messenger, HWND window);
  ~PrismHotKeyCenter();

  PrismHotKeyCenter(const PrismHotKeyCenter&) = delete;
  PrismHotKeyCenter& operator=(const PrismHotKeyCenter&) = delete;

  /// Collects `WM_HOTKEY` for `kHotKeyId`: raises the main window and asks
  /// Dart for the composer caret. Returns true when the message was ours.
  bool HandleHotKey(WPARAM wparam);

  /// Drops the chord and closes the message-only window. Idempotent.
  void Release();

 private:
  void Register(flutter::BinaryMessenger* messenger);
  void HandleMethod(
      const flutter::MethodCall<flutter::EncodableValue>& call,
      std::unique_ptr<flutter::MethodResult<flutter::EncodableValue>> result);
  void HandleRegister(
      const flutter::MethodCall<flutter::EncodableValue>& call,
      std::unique_ptr<flutter::MethodResult<flutter::EncodableValue>> result);

  /// `{ok, registered, spec?}` — the shape both other runners send.
  flutter::EncodableValue StatusValue(bool ok);
  flutter::EncodableValue FailureValue(const char* error);

  /// Frees the current chord; returns false when the system refused.
  bool Ungrab();

  static LRESULT CALLBACK HotKeyWindowProc(HWND window, UINT message,
                                           WPARAM wparam, LPARAM lparam) noexcept;

  HWND main_window_ = nullptr;
  HWND hotkey_window_ = nullptr;
  std::unique_ptr<flutter::MethodChannel<flutter::EncodableValue>> channel_;
  std::mutex mutex_;

  // The chord the system currently holds. `unregister`, `status` and a
  // refused re-registration all keep describing this one, so Dart never
  // loses a working shortcut because a new chord was rejected.
  bool registered_ = false;
  UINT modifiers_ = 0;
  UINT virtual_key_ = 0;
  std::string spec_key_;
  bool spec_control_ = false;
  bool spec_alt_ = false;
  bool spec_shift_ = false;
  bool spec_meta_ = false;

  bool released_ = false;
};

#endif  // RUNNER_PRISM_HOTKEY_H_
