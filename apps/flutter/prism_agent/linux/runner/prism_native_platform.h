#ifndef RUNNER_PRISM_NATIVE_PLATFORM_H_
#define RUNNER_PRISM_NATIVE_PLATFORM_H_

#include <flutter_linux/flutter_linux.h>
#include <gtk/gtk.h>

/// Native half of the three MethodChannels the Dart client talks to.
///
/// Mirrors `macos/Runner/MainFlutterWindow.swift`:
///   * `prism/files`  — `pickFiles` → list of `{path, name, size, mime_type}`;
///   * `prism/system` — `openFeedbackEmail(url)` and `closeWindow`.
/// `prism/hotkey` is intentionally absent: a global shortcut needs an X11 /
/// Wayland backend of its own, so Dart keeps reporting it as unsupported
/// instead of a menu item that would do nothing.
typedef struct _PrismNativePlatform PrismNativePlatform;

/// Registers both channels on `messenger` (the window's Flutter engine) and
/// remembers `window` as the one `closeWindow` closes.
PrismNativePlatform* prism_native_platform_new(FlBinaryMessenger* messenger,
                                               GtkWindow* window);

void prism_native_platform_free(PrismNativePlatform* platform);

// Internal hand-off between the dialog code and the channel handler. The
// MethodCall is kept until the picker closes so the answer travels back on the
// call that asked for it.
gboolean prism_native_platform_pick_in_flight(PrismNativePlatform* platform);
void prism_native_platform_begin_pick(PrismNativePlatform* platform,
                                      FlMethodCall* method_call);
void prism_native_platform_complete_pick(PrismNativePlatform* platform,
                                         FlValue* files,
                                         const gchar* error_message);

void prism_native_platform_close_window(PrismNativePlatform* platform);

/// Sets the window icon from `icon_path`; returns FALSE when the file is not
/// a readable image so the caller keeps the theme default.
gboolean prism_native_platform_install_icon(GtkWindow* window,
                                            const char* icon_path);

/// `xdg-open <url>` on a detached process; used by `openFeedbackEmail`.
void prism_open_feedback_email(const char* url, gboolean* opened,
                               gchar** error_message);

#endif  // RUNNER_PRISM_NATIVE_PLATFORM_H_
