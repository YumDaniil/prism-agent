#ifndef RUNNER_PRISM_HOTKEY_H_
#define RUNNER_PRISM_HOTKEY_H_

#include <flutter_linux/flutter_linux.h>
#include <gtk/gtk.h>

/// Global shortcut, the Linux half of the macOS `prism/hotkey` channel
/// (`PrismGlobalHotKeyCenter` in `macos/Runner/MainFlutterWindow.swift`).
///
/// The channel API is identical, so Dart does not branch:
///   * `register`      {key, control, alt, shift, meta} -> {ok, registered, spec, error}
///   * `unregister`    -> {ok, registered:false}
///   * `status`        -> {ok, registered, spec, error}
///   * `beginCapture`  -> {ok, capturing}
///   * `endCapture`    -> {ok, capturing:false}
/// and the runner pushes `focusComposer` back to Dart when the chord fires.
///
/// X11 only. XGrabKey takes a passive grab on the root window of the default
/// screen; an XSetErrorHandler installed around the grab turns the server's
/// BadAccess into `error: "hotkey_taken"` (the same code the Carbon path
/// answers with), so Dart keeps showing the previously working chord.
///
/// Wayland cannot do this: the protocol has no global shortcut for ordinary
/// clients, and the compositor must not be trusted to invent one. On a
/// Wayland display the channel answers `error: "unsupported"` with a detail
/// that says so, and Dart renders the honest «не поддерживается» state.
typedef struct _PrismHotKey PrismHotKey;

/// Returns a new shortcut object bound to the default GDK display, or nullptr
/// when there is no display. Safe on Wayland: it simply never grabs.
PrismHotKey* prism_hotkey_new(FlBinaryMessenger* messenger, GtkWindow* window);

void prism_hotkey_free(PrismHotKey* hotkey);

#endif  // RUNNER_PRISM_HOTKEY_H_
