#include "prism_hotkey.h"

#include <flutter/standard_method_codec.h>

#include <cstdlib>
#include <string>
#include <variant>
#include <vector>

namespace {

constexpr char kChannelName[] = "prism/hotkey";
constexpr wchar_t kHotKeyWindowClass[] = L"PrismAgentHotKeyWindow";

// A window procedure reports "handled" with a non-zero value.
constexpr LRESULT kHandled = 1;

// `PrismHotKeySpec.key` — an ANSI physical label — to a Win32 virtual-key
// code. Letters and digits are VK codes: Windows reports VK_P for the
// physical P key whatever layout is active, the same rule Carbon follows on
// macOS.
UINT VirtualKeyFor(const std::string& key) {
  if (key.size() == 1) {
    const char character = key[0];
    if ((character >= 'A' && character <= 'Z') ||
        (character >= '0' && character <= '9')) {
      return static_cast<UINT>(character);
    }
    return 0U;
  }
  if (key.size() > 1 && key[0] == 'F' &&
      key.find_first_not_of("0123456789", 1) == std::string::npos) {
    const int number = std::atoi(key.c_str() + 1);
    return number >= 1 && number <= 24 ? static_cast<UINT>(VK_F1 + number - 1)
                                       : 0U;
  }
  struct NamedKey {
    const char* token;
    UINT virtual_key;
  };
  static const NamedKey named[] = {
      {"Space", VK_SPACE},   {"Return", VK_RETURN}, {"Tab", VK_TAB},
      {"Escape", VK_ESCAPE}, {"Left", VK_LEFT},     {"Right", VK_RIGHT},
      {"Up", VK_UP},         {"Down", VK_DOWN},     {"Home", VK_HOME},
      {"End", VK_END},       {"PageUp", VK_PRIOR},  {"PageDown", VK_NEXT},
      {"Delete", VK_DELETE}, {"Backspace", VK_BACK},
  };
  for (const NamedKey& entry : named) {
    if (key == entry.token) {
      return entry.virtual_key;
    }
  }
  return 0U;
}

bool Flag(const flutter::EncodableMap& arguments, const char* name) {
  auto found = arguments.find(flutter::EncodableValue(name));
  if (found == arguments.end()) {
    return false;
  }
  const flutter::EncodableValue& value = found->second;
  return std::holds_alternative<bool>(value) && std::get<bool>(value);
}

const flutter::EncodableMap* ArgumentsOf(
    const flutter::MethodCall<flutter::EncodableValue>& call) {
  const flutter::EncodableValue* arguments = call.arguments();
  if (arguments == nullptr ||
      !std::holds_alternative<flutter::EncodableMap>(*arguments)) {
    return nullptr;
  }
  return &std::get<flutter::EncodableMap>(*arguments);
}

// A chord copied out of the member state, so the lock can be released before
// the system calls that may take time.
struct PrismChord {
  std::string key;
  bool control = false;
  bool alt = false;
  bool shift = false;
  bool meta = false;
};

flutter::EncodableValue SpecValue(const PrismChord& chord) {
  flutter::EncodableMap spec;
  spec[flutter::EncodableValue("key")] = flutter::EncodableValue(chord.key);
  spec[flutter::EncodableValue("control")] =
      flutter::EncodableValue(chord.control);
  spec[flutter::EncodableValue("alt")] = flutter::EncodableValue(chord.alt);
  spec[flutter::EncodableValue("shift")] = flutter::EncodableValue(chord.shift);
  spec[flutter::EncodableValue("meta")] = flutter::EncodableValue(chord.meta);
  return flutter::EncodableValue(spec);
}

flutter::EncodableValue Answer(bool ok, bool registered, const PrismChord* chord,
                               const char* error) {
  flutter::EncodableMap answer;
  answer[flutter::EncodableValue("ok")] = flutter::EncodableValue(ok);
  answer[flutter::EncodableValue("registered")] =
      flutter::EncodableValue(registered);
  if (chord != nullptr && !chord->key.empty()) {
    answer[flutter::EncodableValue("spec")] = SpecValue(*chord);
  }
  if (error != nullptr) {
    answer[flutter::EncodableValue("error")] =
        flutter::EncodableValue(std::string(error));
  }
  return flutter::EncodableValue(answer);
}

}  // namespace

PrismHotKeyCenter::PrismHotKeyCenter(flutter::BinaryMessenger* messenger,
                                     HWND window)
    : main_window_(window) {
  // A message-only window owns nothing visible: `RegisterHotKey` only needs
  // a window to receive `WM_HOTKEY`, and an invisible one cannot steal focus
  // or appear in Alt+Tab. Its procedure forwards to this instance through
  // GWLP_USERDATA.
  WNDCLASSEXW window_class{};
  window_class.cbSize = sizeof(window_class);
  window_class.lpfnWndProc = &PrismHotKeyCenter::HotKeyWindowProc;
  window_class.hInstance = ::GetModuleHandleW(nullptr);
  window_class.lpszClassName = kHotKeyWindowClass;
  const ATOM atom = ::RegisterClassExW(&window_class);
  if (atom != 0 || ::GetLastError() == ERROR_CLASS_ALREADY_EXISTS) {
    hotkey_window_ =
        ::CreateWindowExW(0, kHotKeyWindowClass, L"", 0, 0, 0, 0, 0,
                          HWND_MESSAGE, nullptr, window_class.hInstance, this);
  }

  channel_.reset(new flutter::MethodChannel<flutter::EncodableValue>(
      messenger, kChannelName, &flutter::StandardMethodCodec::GetInstance()));
  channel_->SetMethodCallHandler(
      [this](const flutter::MethodCall<flutter::EncodableValue>& call,
             std::unique_ptr<flutter::MethodResult<flutter::EncodableValue>>
                 result) { HandleMethod(call, std::move(result)); });
}

PrismHotKeyCenter::~PrismHotKeyCenter() { Release(); }

void PrismHotKeyCenter::Release() {
  if (released_) {
    return;
  }
  released_ = true;
  Ungrab();
  if (channel_) {
    channel_->SetMethodCallHandler(nullptr);
    channel_.reset();
  }
  if (hotkey_window_ != nullptr) {
    ::SetWindowLongPtrW(hotkey_window_, GWLP_USERDATA, 0);
    ::DestroyWindow(hotkey_window_);
    hotkey_window_ = nullptr;
  }
}

bool PrismHotKeyCenter::Ungrab() {
  HWND window = nullptr;
  {
    std::lock_guard<std::mutex> lock(mutex_);
    if (!registered_) {
      return true;
    }
    registered_ = false;
    window = hotkey_window_;
  }
  // UnregisterHotKey fails only for a bogus id or window; the chord is gone
  // either way once the window is destroyed, so the result is informational.
  return window == nullptr || ::UnregisterHotKey(window, kHotKeyId) != FALSE;
}

LRESULT CALLBACK PrismHotKeyCenter::HotKeyWindowProc(HWND window, UINT message,
                                                     WPARAM wparam,
                                                     LPARAM lparam) noexcept {
  if (message == WM_NCCREATE) {
    auto* created = reinterpret_cast<CREATESTRUCTW*>(lparam);
    ::SetWindowLongPtrW(window, GWLP_USERDATA,
                        reinterpret_cast<LONG_PTR>(created->lpCreateParams));
  }
  auto* self = reinterpret_cast<PrismHotKeyCenter*>(
      ::GetWindowLongPtrW(window, GWLP_USERDATA));
  if (self != nullptr && self->HandleHotKey(wparam)) {
    return kHandled;
  }
  return ::DefWindowProcW(window, message, wparam, lparam);
}

bool PrismHotKeyCenter::HandleHotKey(WPARAM wparam) {
  if (static_cast<int>(wparam) != kHotKeyId) {
    return false;
  }
  {
    std::lock_guard<std::mutex> lock(mutex_);
    if (!registered_) {
      return true;  // A late message for a chord already released.
    }
  }
  HWND target = main_window_;
  if (target != nullptr) {
    // A shortcut pressed from another application must bring this one
    // forward: restore it if minimised, then raise it. SetForegroundWindow
    // can be refused by the shell's foreground lock; the restore and the
    // Dart call still run, so the composer stays reachable.
    if (::IsIconic(target)) {
      ::ShowWindow(target, SW_RESTORE);
    }
    ::ShowWindow(target, SW_SHOW);
    ::SetForegroundWindow(target);
  }
  if (channel_) {
    channel_->InvokeMethod("focusComposer", nullptr);
  }
  return true;
}

void PrismHotKeyCenter::HandleMethod(
    const flutter::MethodCall<flutter::EncodableValue>& call,
    std::unique_ptr<flutter::MethodResult<flutter::EncodableValue>> result) {
  const std::string& method = call.method_name();
  if (method == "register") {
    HandleRegister(call, std::move(result));
    return;
  }
  if (method == "unregister") {
    Ungrab();
    result->Success(Answer(true, false, nullptr, nullptr));
    return;
  }
  if (method == "status") {
    PrismChord chord;
    bool registered = false;
    {
      std::lock_guard<std::mutex> lock(mutex_);
      registered = registered_;
      chord = PrismChord{spec_key_, spec_control_, spec_alt_, spec_shift_,
                    spec_meta_};
    }
    result->Success(Answer(true, registered, &chord, nullptr));
    return;
  }
  if (method == "beginCapture" || method == "endCapture") {
    // The Win32 runner has no native menu accelerators (the menu is a Flutter
    // menu), so recording needs nothing suspended; acknowledging keeps the
    // Dart recorder path identical to macOS and Linux.
    flutter::EncodableMap answer;
    answer[flutter::EncodableValue("ok")] = flutter::EncodableValue(true);
    answer[flutter::EncodableValue("capturing")] =
        flutter::EncodableValue(method == "beginCapture");
    result->Success(flutter::EncodableValue(answer));
    return;
  }
  result->NotImplemented();
}

void PrismHotKeyCenter::HandleRegister(
    const flutter::MethodCall<flutter::EncodableValue>& call,
    std::unique_ptr<flutter::MethodResult<flutter::EncodableValue>> result) {
  const flutter::EncodableMap* arguments = ArgumentsOf(call);
  if (arguments == nullptr) {
    result->Error("registration_failed", "register needs a spec map");
    return;
  }
  PrismChord next;
  auto key_value = arguments->find(flutter::EncodableValue("key"));
  if (key_value != arguments->end() &&
      std::holds_alternative<std::string>(key_value->second)) {
    next.key = std::get<std::string>(key_value->second);
  }
  next.control = Flag(*arguments, "control");
  next.alt = Flag(*arguments, "alt");
  next.shift = Flag(*arguments, "shift");
  next.meta = Flag(*arguments, "meta");

  const UINT virtual_key = VirtualKeyFor(next.key);
  if (virtual_key == 0) {
    result->Success(Answer(false, false, nullptr, "unsupported_key"));
    return;
  }
  // Same rule as Dart's `validate`: a chord without Ctrl, Alt or Super would
  // steal an ordinary key from every application. On Windows the Super (Win)
  // key belongs to the shell, but `MOD_WIN` is still honoured.
  if (!next.control && !next.alt && !next.meta) {
    result->Success(Answer(false, false, nullptr, "missing_modifier"));
    return;
  }
  UINT modifiers = 0;
  if (next.control) {
    modifiers |= MOD_CONTROL;
  }
  if (next.alt) {
    modifiers |= MOD_ALT;
  }
  if (next.shift) {
    modifiers |= MOD_SHIFT;
  }
  if (next.meta) {
    modifiers |= MOD_WIN;
  }

  bool previous_registered = false;
  UINT previous_modifiers = 0;
  UINT previous_key = 0;
  PrismChord previous;
  {
    std::lock_guard<std::mutex> lock(mutex_);
    previous_registered = registered_;
    previous_modifiers = modifiers_;
    previous_key = virtual_key_;
    previous = PrismChord{spec_key_, spec_control_, spec_alt_, spec_shift_,
                     spec_meta_};
  }
  if (previous_registered && virtual_key == previous_key &&
      modifiers == previous_modifiers) {
    // Already held: a second RegisterHotKey would be a no-op the system
    // does not report, and there is nothing new to tell Dart.
    result->Success(Answer(true, true, &previous, nullptr));
    return;
  }

  if (hotkey_window_ == nullptr) {
    // Without a window there is nothing for `RegisterHotKey` to post to:
    // report the refusal instead of a chord that would never fire.
    result->Success(Answer(false, false, nullptr, "unsupported"));
    return;
  }
  Ungrab();

  // The whole answer rests on this call: success is reported only when the
  // system really granted the chord.
  if (::RegisterHotKey(hotkey_window_, kHotKeyId, modifiers, virtual_key) ==
      FALSE) {
    const DWORD code = ::GetLastError();
    const char* error = code == ERROR_HOTKEY_ALREADY_REGISTERED
                            ? "hotkey_taken"
                            : "registration_failed";
    // Put the old chord back: Dart keeps showing it as still working.
    bool restored = false;
    if (previous_registered) {
      restored = ::RegisterHotKey(hotkey_window_, kHotKeyId,
                                  previous_modifiers, previous_key) != FALSE;
    }
    if (restored) {
      {
        std::lock_guard<std::mutex> lock(mutex_);
        registered_ = true;
        modifiers_ = previous_modifiers;
        virtual_key_ = previous_key;
      }
      result->Success(Answer(false, true, &previous, error));
    } else {
      result->Success(Answer(false, false, nullptr, error));
    }
    return;
  }

  {
    std::lock_guard<std::mutex> lock(mutex_);
    registered_ = true;
    modifiers_ = modifiers;
    virtual_key_ = virtual_key;
    spec_key_ = next.key;
    spec_control_ = next.control;
    spec_alt_ = next.alt;
    spec_shift_ = next.shift;
    spec_meta_ = next.meta;
  }
  result->Success(Answer(true, true, &next, nullptr));
}
