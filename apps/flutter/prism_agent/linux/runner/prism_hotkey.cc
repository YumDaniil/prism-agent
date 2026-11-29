#include "prism_hotkey.h"

#include <X11/XKBlib.h>
#include <X11/Xlib.h>
#include <gdk/gdkx.h>

#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>

struct _PrismHotKey {
  FlMethodChannel* channel = nullptr;
  GtkWindow* window = nullptr;
  Display* display = nullptr;
  gboolean wayland = FALSE;

  // The chord the server currently holds. `unregister`, `status` and a
  // refused re-registration all keep describing this one, so Dart never
  // loses a working shortcut because a new chord was rejected.
  KeyCode keycode = 0;
  unsigned int modifiers = 0;
  gboolean registered = FALSE;
  std::string spec_key;
  gboolean spec_control = FALSE;
  gboolean spec_alt = FALSE;
  gboolean spec_shift = FALSE;
  gboolean spec_meta = FALSE;
};

namespace {

constexpr char kChannelName[] = "prism/hotkey";

/// The error handler is only live around a grab, so an unrelated BadWindow
/// elsewhere in GTK's event path is never swallowed.
struct GrabErrorProbe {
  int error_code = 0;  // -1 = Xlib has no external handler: it never reports.
};

GrabErrorProbe g_probe;
XErrorHandler g_forward = nullptr;

int grab_error_handler(Display* display, XErrorEvent* event);

void begin_probe(Display* display) {
  // XSetErrorHandler returns nullptr when no handler was installed; Xlib then
  // prints a non-fatal BadAccess and continues, so it is invisible here.
  g_forward = XSetErrorHandler(grab_error_handler);
  g_probe.error_code = g_forward != nullptr ? 0 : -1;
  (void)display;
}

void end_probe(Display* display) {
  XSetErrorHandler(g_forward);
  g_forward = nullptr;
  // Keep a converted error across the restore: XSetErrorHandler may itself
  // process the queued error.
  (void)display;
}

int grab_error_handler(Display* display, XErrorEvent* event) {
  g_probe.error_code = event->error_code;
  // Errors outside our grab are still reported the way the previous handler
  // did, so GTK does not lose an unrelated error to this probe.
  if (g_forward != nullptr) {
    return g_forward(display, event);
  }
  return 0;
}

/// Caps Lock and Num Lock are part of the event state, so a grab on
/// Control|Alt is only delivered when both are off. The same grab is made
/// for every combination the two locks can add.
unsigned int lock_modifier_mask(Display* display, const char* keysym_name) {
  const KeyCode keycode = XKeysymToKeycode(display, XStringToKeysym(keysym_name));
  if (keycode == 0) {
    return 0;
  }
  XModifierKeymap* map = XGetModifierMapping(display);
  unsigned int mask = 0;
  if (map != nullptr) {
    for (int modifier = 0; modifier < 8; ++modifier) {
      for (int slot = 0; slot < map->max_keypermod; ++slot) {
        if (map->modifiermap[modifier * map->max_keypermod + slot] == keycode) {
          mask |= static_cast<unsigned int>(1u << modifier);
        }
      }
    }
    XFreeModifiermap(map);
  }
  return mask;
}

unsigned int lock_bits(Display* display) {
  return lock_modifier_mask(display, "Num_Lock") |
         lock_modifier_mask(display, "Caps_Lock");
}

std::vector<unsigned int> grab_variants(Display* display,
                                        unsigned int modifiers) {
  const unsigned int extra = lock_bits(display) & ~modifiers;
  return {modifiers, modifiers | (extra & 1u), modifiers | (extra & 2u),
          modifiers | (extra & 3u)};
}

/// Applies (or releases) every lock-state variant of one chord. Returns FALSE
/// only for a grab refused by the server, so the caller can keep a working
/// chord instead of reporting a half-installed one.
bool apply_variants(Display* display, KeyCode keycode,
                    unsigned int modifiers, bool ungrab) {
  begin_probe(display);
  for (unsigned int variant : grab_variants(display, modifiers)) {
    if (ungrab) {
      XUngrabKey(display, keycode, variant, DefaultRootWindow(display));
    } else {
      XGrabKey(display, keycode, variant, DefaultRootWindow(display), False,
               GrabModeAsync, GrabModeAsync);
    }
  }
  XSync(display, False);
  const int error_code = ungrab ? 0 : g_probe.error_code;
  end_probe(display);
  return error_code == 0 || error_code == -1;
}

/// `PrismHotKeySpec.key` (an ANSI physical label) to the X keysym. Letters
/// deliberately ignore the active layout, the same rule Carbon follows on
/// macOS.
KeySym keysym_for(const std::string& key) {
  if (key.size() == 1) {
    const char character = key[0];
    if (character >= 'A' && character <= 'Z') {
      const char lower = static_cast<char>(character - 'A' + 'a');
      return XStringToKeysym(std::string(1, lower).c_str());
    }
    if (character >= '0' && character <= '9') {
      return XStringToKeysym(std::string(1, character).c_str());
    }
    return NoSymbol;
  }
  if (key.size() > 1 && key[0] == 'F' &&
      key.find_first_not_of("0123456789", 1) == std::string::npos) {
    const int number = std::atoi(key.c_str() + 1);
    return number >= 1 && number <= 24 ? XK_F1 + number - 1 : NoSymbol;
  }
  struct NamedKey {
    const char* token;
    KeySym keysym;
  };
  static const NamedKey named[] = {
      {"Space", XK_space},    {"Return", XK_Return},   {"Tab", XK_Tab},
      {"Escape", XK_Escape},  {"Left", XK_Left},       {"Right", XK_Right},
      {"Up", XK_Up},          {"Down", XK_Down},       {"Home", XK_Home},
      {"End", XK_End},        {"PageUp", XK_Page_Up},  {"PageDown", XK_Page_Down},
      {"Delete", XK_Delete},  {"Backspace", XK_BackSpace},
  };
  for (const NamedKey& entry : named) {
    if (key == entry.token) {
      return entry.keysym;
    }
  }
  return NoSymbol;
}

void ungrab_chord(PrismHotKey* hotkey) {
  if (!hotkey->registered || hotkey->display == nullptr) {
    hotkey->registered = FALSE;
    return;
  }
  apply_variants(hotkey->display, hotkey->keycode, hotkey->modifiers, true);
  hotkey->registered = FALSE;
}

gboolean grab_chord(PrismHotKey* hotkey, KeyCode keycode,
                    unsigned int modifiers) {
  if (!apply_variants(hotkey->display, keycode, modifiers, false)) {
    // Roll back the variants that did succeed: a half-grab would fire only
    // with one lock state and confuse every later status read.
    apply_variants(hotkey->display, keycode, modifiers, true);
    return FALSE;
  }
  return TRUE;
}

GdkFilterReturn x_filter(GdkXEvent* xevent, GdkEvent* /*event*/,
                         gpointer user_data) {
  auto* hotkey = static_cast<PrismHotKey*>(user_data);
  if (hotkey == nullptr || !hotkey->registered || hotkey->display == nullptr) {
    return GDK_FILTER_CONTINUE;
  }
  XEvent* event = static_cast<XEvent*>(xevent);
  if (event->type != KeyPress || event->xkey.keycode != hotkey->keycode) {
    return GDK_FILTER_CONTINUE;
  }
  const unsigned int normalized =
      event->xkey.state & ~(lock_bits(hotkey->display) & ~hotkey->modifiers);
  if (normalized != hotkey->modifiers) {
    return GDK_FILTER_CONTINUE;
  }
  if (hotkey->window != nullptr) {
    gtk_window_deiconify(hotkey->window);
    gtk_window_present(hotkey->window);
  }
  if (hotkey->channel != nullptr) {
    fl_method_channel_invoke_method(hotkey->channel, "focusComposer", nullptr,
                                    nullptr, nullptr, nullptr);
  }
  return GDK_FILTER_REMOVE;  // The press belonged to the grab, not to a window.
}

FlValue* spec_value(const PrismHotKey* hotkey) {
  FlValue* spec = fl_value_new_map();
  fl_value_set_string_take(spec, "key",
                           fl_value_new_string(hotkey->spec_key.c_str()));
  fl_value_set_string_take(spec, "control",
                           fl_value_new_bool(hotkey->spec_control));
  fl_value_set_string_take(spec, "alt", fl_value_new_bool(hotkey->spec_alt));
  fl_value_set_string_take(spec, "shift",
                           fl_value_new_bool(hotkey->spec_shift));
  fl_value_set_string_take(spec, "meta", fl_value_new_bool(hotkey->spec_meta));
  return spec;
}

void respond(FlMethodCall* call, FlMethodResponse* response) {
  fl_method_call_respond(call, response, nullptr);
}

void respond_status(PrismHotKey* hotkey, FlMethodCall* call) {
  g_autoptr(FlValue) answer = fl_value_new_map();
  fl_value_set_string_take(answer, "ok", fl_value_new_bool(hotkey->registered));
  fl_value_set_string_take(answer, "registered",
                           fl_value_new_bool(hotkey->registered));
  if (!hotkey->spec_key.empty()) {
    fl_value_set_string_take(answer, "spec", spec_value(hotkey));
  }
  if (hotkey->wayland) {
    fl_value_set_string_take(answer, "error",
                             fl_value_new_string("unsupported"));
    fl_value_set_string_take(
        answer, "detail",
        fl_value_new_string(
            "Wayland does not allow global hotkeys; run Prism in an X11 "
            "session (GDK_BACKEND=x11 on a Wayland session is not enough: "
            "the grab is session-wide and the compositor owns the input)."));
  }
  respond(call, FL_METHOD_RESPONSE(fl_method_success_response_new(answer)));
}

void respond_unsupported_wayland(FlMethodCall* call) {
  g_autoptr(FlValue) answer = fl_value_new_map();
  fl_value_set_string_take(answer, "ok", fl_value_new_bool(FALSE));
  fl_value_set_string_take(answer, "registered", fl_value_new_bool(FALSE));
  fl_value_set_string_take(answer, "error", fl_value_new_string("unsupported"));
  fl_value_set_string_take(
      answer, "detail",
      fl_value_new_string(
          "Wayland does not allow global hotkeys; run Prism in an X11 "
          "session."));
  respond(call, FL_METHOD_RESPONSE(fl_method_success_response_new(answer)));
}

void handle_register(PrismHotKey* hotkey, FlMethodCall* call) {
  if (hotkey->wayland || hotkey->display == nullptr) {
    respond_unsupported_wayland(call);
    return;
  }
  FlValue* arguments = fl_method_call_get_args(call);
  if (arguments == nullptr || fl_value_get_type(arguments) != FL_VALUE_TYPE_MAP) {
    respond(call, FL_METHOD_RESPONSE(fl_method_error_response_new(
                      "registration_failed", "register needs a spec map",
                      nullptr)));
    return;
  }
  FlValue* key_value = fl_value_lookup_string(arguments, "key");
  const char* key = key_value != nullptr &&
                            fl_value_get_type(key_value) == FL_VALUE_TYPE_STRING
                        ? fl_value_get_string(key_value)
                        : "";
  auto flag = [arguments](const char* name) {
    FlValue* value = fl_value_lookup_string(arguments, name);
    return value != nullptr && fl_value_get_type(value) == FL_VALUE_TYPE_BOOL &&
           fl_value_get_bool(value);
  };
  gboolean control = flag("control");
  gboolean alt = flag("alt");
  gboolean shift = flag("shift");
  gboolean meta = flag("meta");

  const KeySym keysym = keysym_for(key);
  if (keysym == NoSymbol) {
    g_autoptr(FlValue) answer = fl_value_new_map();
    fl_value_set_string_take(answer, "ok", fl_value_new_bool(FALSE));
    fl_value_set_string_take(answer, "registered", fl_value_new_bool(FALSE));
    fl_value_set_string_take(answer, "error",
                             fl_value_new_string("unsupported_key"));
    respond(call,
            FL_METHOD_RESPONSE(fl_method_success_response_new(answer)));
    return;
  }
  // Same rule as Dart's `validate`: a chord without Ctrl, Alt or Super would
  // steal an ordinary key from every application.
  if (!control && !alt && !meta) {
    g_autoptr(FlValue) answer = fl_value_new_map();
    fl_value_set_string_take(answer, "ok", fl_value_new_bool(FALSE));
    fl_value_set_string_take(answer, "registered", fl_value_new_bool(FALSE));
    fl_value_set_string_take(answer, "error",
                             fl_value_new_string("missing_modifier"));
    respond(call,
            FL_METHOD_RESPONSE(fl_method_success_response_new(answer)));
    return;
  }

  const KeyCode keycode = XKeysymToKeycode(hotkey->display, keysym);
  unsigned int modifiers = 0;
  if (control) modifiers |= ControlMask;
  if (alt) modifiers |= Mod1Mask;
  if (shift) modifiers |= ShiftMask;
  if (meta) modifiers |= Mod4Mask;

  if (hotkey->registered && keycode == hotkey->keycode &&
      modifiers == hotkey->modifiers) {
    respond_status(hotkey, call);  // Already held: a second grab would leak.
    return;
  }

  const gboolean previous_registered = hotkey->registered;
  const KeyCode previous_keycode = hotkey->keycode;
  const unsigned int previous_modifiers = hotkey->modifiers;
  if (previous_registered) {
    ungrab_chord(hotkey);
  }
  if (!grab_chord(hotkey, keycode, modifiers)) {
    // Put the old chord back: Dart keeps showing it as still working.
    if (previous_registered) {
      grab_chord(hotkey, previous_keycode, previous_modifiers);
      hotkey->registered = TRUE;
    }
    g_autoptr(FlValue) answer = fl_value_new_map();
    fl_value_set_string_take(answer, "ok", fl_value_new_bool(FALSE));
    fl_value_set_string_take(answer, "registered",
                             fl_value_new_bool(hotkey->registered));
    if (previous_registered) {
      fl_value_set_string_take(answer, "spec", spec_value(hotkey));
    }
    fl_value_set_string_take(answer, "error",
                             fl_value_new_string("hotkey_taken"));
    respond(call, FL_METHOD_RESPONSE(fl_method_success_response_new(answer)));
    return;
  }

  hotkey->registered = TRUE;
  hotkey->keycode = keycode;
  hotkey->modifiers = modifiers;
  hotkey->spec_key = key;
  hotkey->spec_control = control;
  hotkey->spec_alt = alt;
  hotkey->spec_shift = shift;
  hotkey->spec_meta = meta;
  respond_status(hotkey, call);
}

void handle_method(PrismHotKey* hotkey, FlMethodCall* call) {
  const gchar* method = fl_method_call_get_name(call);
  if (g_strcmp0(method, "register") == 0) {
    handle_register(hotkey, call);
  } else if (g_strcmp0(method, "unregister") == 0) {
    ungrab_chord(hotkey);
    g_autoptr(FlValue) answer = fl_value_new_map();
    fl_value_set_string_take(answer, "ok", fl_value_new_bool(TRUE));
    fl_value_set_string_take(answer, "registered", fl_value_new_bool(FALSE));
    respond(call, FL_METHOD_RESPONSE(fl_method_success_response_new(answer)));
  } else if (g_strcmp0(method, "status") == 0) {
    respond_status(hotkey, call);
  } else if (g_strcmp0(method, "beginCapture") == 0 ||
             g_strcmp0(method, "endCapture") == 0) {
    // No native menu accelerators exist in the GTK runner, so recording needs
    // nothing suspended; acknowledging keeps the Dart recorder path identical.
    g_autoptr(FlValue) answer = fl_value_new_map();
    fl_value_set_string_take(answer, "ok", fl_value_new_bool(TRUE));
    fl_value_set_string_take(answer, "capturing",
                             fl_value_new_bool(g_strcmp0(method, "beginCapture") == 0));
    respond(call, FL_METHOD_RESPONSE(fl_method_success_response_new(answer)));
  } else {
    respond(call,
            FL_METHOD_RESPONSE(fl_method_not_implemented_response_new()));
  }
}

void method_call_cb(FlMethodChannel* /*channel*/, FlMethodCall* method_call,
                    gpointer user_data) {
  handle_method(static_cast<PrismHotKey*>(user_data), method_call);
}

}  // namespace

PrismHotKey* prism_hotkey_new(FlBinaryMessenger* messenger, GtkWindow* window) {
  g_return_val_if_fail(FL_IS_BINARY_MESSENGER(messenger), nullptr);
  PrismHotKey* hotkey = g_new0(PrismHotKey, 1);
  hotkey->window = window;
  GdkDisplay* display = gdk_display_get_default();
  // GDK 3.24 does not export a Wayland type check; the backend's display
  // name is `wayland-*` on Wayland and a host string on X11.
  const gchar* display_name =
      display != nullptr ? gdk_display_get_name(display) : nullptr;
  hotkey->wayland =
      display != nullptr &&
      (g_str_has_prefix(display_name, "wayland-") || !GDK_IS_X11_DISPLAY(display));
  if (display != nullptr && GDK_IS_X11_DISPLAY(display)) {
    hotkey->display = GDK_DISPLAY_XDISPLAY(display);
    // The root window filter sees the passive grab's KeyPress before GNOME
    // Shell or the focused window does.
    gdk_window_add_filter(nullptr, x_filter, hotkey);
  }
  hotkey->channel = fl_method_channel_new(
      messenger, kChannelName, FL_METHOD_CODEC(fl_standard_method_codec_new()));
  fl_method_channel_set_method_call_handler(hotkey->channel, method_call_cb,
                                            hotkey, nullptr);
  return hotkey;
}

void prism_hotkey_free(PrismHotKey* hotkey) {
  if (hotkey == nullptr) {
    return;
  }
  ungrab_chord(hotkey);
  if (hotkey->display != nullptr) {
    gdk_window_remove_filter(nullptr, x_filter, hotkey);
  }
  g_clear_object(&hotkey->channel);
  g_free(hotkey);
}
