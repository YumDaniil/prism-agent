#include "prism_native_platform.h"

#include <flutter_linux/flutter_linux.h>
#include <gtk/gtk.h>

#include <cstdint>
#include <cstring>
#include <string>

#include "prism_hotkey.h"

struct _PrismNativePlatform {
  FlMethodChannel* files_channel;
  FlMethodChannel* system_channel;
  PrismHotKey* hotkey;
  GtkWindow* window;
  FlMethodCall* pending_pick;
};

namespace {

constexpr char kFilesChannelName[] = "prism/files";
constexpr char kSystemChannelName[] = "prism/system";

// `xdg-open` gets the same `mailto:` URI Dart sends the macOS runner.
// `g_spawn_async` leaves it running after the answer is sent, so a slow mail
// client never blocks the UI isolate.
void open_feedback_email(const char* url, std::string* error_message,
                         bool* opened) {
  *opened = false;
  const gchar* argv[] = {"xdg-open", url, nullptr};
  GError* error = nullptr;
  if (g_spawn_async(nullptr, const_cast<gchar**>(argv), nullptr,
                    G_SPAWN_SEARCH_PATH, nullptr, nullptr, nullptr, &error)) {
    *opened = true;
    return;
  }
  *error_message = error != nullptr ? error->message : "g_spawn failed";
  if (error != nullptr) {
    g_error_free(error);
  }
}

std::string mime_type_for(const std::string& path) {
  const size_t dot = path.find_last_of('.');
  if (dot == std::string::npos) {
    return "";
  }
  std::string extension = path.substr(dot + 1);
  for (char& character : extension) {
    character = static_cast<char>(g_ascii_tolower(character));
  }
  const struct {
    const char* extension;
    const char* mime;
  } known[] = {
      {"png", "image/png"},    {"jpg", "image/jpeg"},  {"jpeg", "image/jpeg"},
      {"gif", "image/gif"},    {"webp", "image/webp"}, {"txt", "text/plain"},
      {"md", "text/markdown"}, {"csv", "text/csv"},    {"json", "application/json"},
      {"html", "text/html"},   {"htm", "text/html"},   {"xml", "application/xml"},
      {"yaml", "text/yaml"},   {"yml", "text/yaml"},   {"toml", "text/plain"},
      {"css", "text/css"},     {"js", "text/javascript"},
      {"ts", "text/plain"},    {"py", "text/x-python"},
      {"swift", "text/plain"}, {"pdf", "application/pdf"},
  };
  for (const auto& entry : known) {
    if (extension == entry.extension) {
      return entry.mime;
    }
  }
  return "";
}

std::string base_name(const std::string& path) {
  const size_t slash = path.find_last_of('/');
  return slash == std::string::npos ? path : path.substr(slash + 1);
}

// Runs `zenity --file-selection --multiple` and answers with one map per
// file: `path`, `name`, `size`, `mime_type` — the exact shape the macOS
// runner sends. zenity exits 0 on a selection and 1 when the dialog is
// cancelled.
void pick_files_with_zenity(PrismNativePlatform* platform) {
  gchar* stdout_text = nullptr;
  gchar* stderr_text = nullptr;
  gint status = 0;
  GError* spawn_error = nullptr;
  const gchar* argv[] = {
      "zenity",
      "--file-selection",
      "--multiple",
      "--separator=\n",
      "--title=Выберите файлы",
      "--file-filter=*.png *.jpg *.jpeg *.gif *.webp *.txt *.md *.csv *.json "
      "*.html *.htm *.xml *.yaml *.yml *.toml *.ini *.log *.py *.swift *.js "
      "*.jsx *.ts *.tsx *.c *.h *.cc *.cpp *.hpp *.rs *.go *.java *.kt *.sh "
      "*.sql *.css",
      nullptr,
  };
  const gboolean spawned =
      g_spawn_sync(nullptr, const_cast<gchar**>(argv), nullptr,
                   G_SPAWN_SEARCH_PATH, nullptr, nullptr, &stdout_text,
                   &stderr_text, &status, &spawn_error);
  g_free(stderr_text);

  if (!spawned) {
    const std::string message =
        spawn_error != nullptr ? spawn_error->message : "zenity did not start";
    if (spawn_error != nullptr) {
      g_error_free(spawn_error);
    }
    g_free(stdout_text);
    prism_native_platform_complete_pick(platform, nullptr, message.c_str());
    return;
  }

  if (status != 0) {
    g_free(stdout_text);
    // Cancelled (1) or closed by the window manager (5): Dart turns the
    // empty answer into `AttachmentPickResult.cancelled`.
    prism_native_platform_complete_pick(platform, nullptr, nullptr);
    return;
  }

  g_autoptr(FlValue) result = fl_value_new_list();
  if (stdout_text != nullptr) {
    gchar** lines = g_strsplit(stdout_text, "\n", -1);
    for (guint index = 0; lines[index] != nullptr; ++index) {
      const std::string path = lines[index];
      if (path.empty()) {
        continue;
      }
      GFile* file = g_file_new_for_path(path.c_str());
      GFileInfo* info = g_file_query_info(
          file,
          G_FILE_ATTRIBUTE_STANDARD_NAME "," G_FILE_ATTRIBUTE_STANDARD_SIZE,
          G_FILE_QUERY_INFO_NONE, nullptr, nullptr);
      g_object_unref(file);
      if (info == nullptr) {
        continue;  // Vanished between pick and read: never report it.
      }
      g_autoptr(FlValue) row = fl_value_new_map();
      fl_value_set_string_take(row, "path", fl_value_new_string(path.c_str()));
      fl_value_set_string_take(row, "name",
                               fl_value_new_string(base_name(path).c_str()));
      fl_value_set_string_take(
          row, "size",
          fl_value_new_int(static_cast<int64_t>(g_file_info_get_size(info))));
      fl_value_set_string_take(
          row, "mime_type",
          fl_value_new_string(mime_type_for(path).c_str()));
      g_object_unref(info);
      fl_value_append_take(result, fl_value_ref(row));
    }
    g_strfreev(lines);
  }
  g_free(stdout_text);
  prism_native_platform_complete_pick(platform, result, nullptr);
}

// Runs `zenity --file-selection --directory` and answers with the chosen
// absolute path as one string — the same channel and the same one-dialog-at-a-
// time rule as the file picker. zenity exits 0 on a selection and 1 when the
// dialog is cancelled.
void pick_directory_with_zenity(PrismNativePlatform* platform) {
  gchar* stdout_text = nullptr;
  gchar* stderr_text = nullptr;
  gint status = 0;
  GError* spawn_error = nullptr;
  const gchar* argv[] = {
      "zenity",
      "--file-selection",
      "--directory",
      "--title=Выберите папку с ядром Prism",
      nullptr,
  };
  const gboolean spawned =
      g_spawn_sync(nullptr, const_cast<gchar**>(argv), nullptr,
                   G_SPAWN_SEARCH_PATH, nullptr, nullptr, &stdout_text,
                   &stderr_text, &status, &spawn_error);
  g_free(stderr_text);

  if (!spawned) {
    const std::string message =
        spawn_error != nullptr ? spawn_error->message : "zenity did not start";
    if (spawn_error != nullptr) {
      g_error_free(spawn_error);
    }
    g_free(stdout_text);
    prism_native_platform_complete_pick(platform, nullptr, message.c_str());
    return;
  }

  if (status != 0 || stdout_text == nullptr) {
    g_free(stdout_text);
    // Cancelled: an empty answer, exactly like the file picker.
    prism_native_platform_complete_pick(platform, nullptr, nullptr);
    return;
  }

  std::string path = stdout_text;
  g_free(stdout_text);
  while (!path.empty() && (path.back() == '\n' || path.back() == '\r')) {
    path.pop_back();
  }
  g_autoptr(FlValue) result = fl_value_new_string(path.c_str());
  prism_native_platform_complete_pick(platform, result, nullptr);
}

void handle_files_channel(PrismNativePlatform* platform,
                          FlMethodCall* method_call) {
  const gchar* method = fl_method_call_get_name(method_call);
  const bool is_files = g_strcmp0(method, "pickFiles") == 0;
  const bool is_directory = g_strcmp0(method, "pickDirectory") == 0;
  if (!is_files && !is_directory) {
    g_autoptr(FlMethodResponse) response =
        FL_METHOD_RESPONSE(fl_method_not_implemented_response_new());
    fl_method_call_respond(method_call, response, nullptr);
    return;
  }
  if (prism_native_platform_pick_in_flight(platform)) {
    g_autoptr(FlMethodResponse) response = FL_METHOD_RESPONSE(
        fl_method_error_response_new("busy", "The picker is already open",
                                     nullptr));
    fl_method_call_respond(method_call, response, nullptr);
    return;
  }
  // The answer goes back on this exact call once the dialog has closed.
  prism_native_platform_begin_pick(platform, method_call);
  if (is_directory) {
    pick_directory_with_zenity(platform);
  } else {
    pick_files_with_zenity(platform);
  }
}

void handle_system_channel(PrismNativePlatform* platform,
                           FlMethodCall* method_call) {
  const gchar* method = fl_method_call_get_name(method_call);
  g_autoptr(FlMethodResponse) response = nullptr;

  if (g_strcmp0(method, "openFeedbackEmail") == 0) {
    FlValue* arguments = fl_method_call_get_args(method_call);
    const gchar* url = arguments != nullptr &&
                               fl_value_get_type(arguments) ==
                                   FL_VALUE_TYPE_STRING
                           ? fl_value_get_string(arguments)
                           : nullptr;
    if (url == nullptr || *url == '\0') {
      response = FL_METHOD_RESPONSE(fl_method_error_response_new(
          "bad_address", "No e-mail address", nullptr));
    } else {
      std::string message;
      bool opened = false;
      open_feedback_email(url, &message, &opened);
      response = opened
                     ? FL_METHOD_RESPONSE(
                           fl_method_success_response_new(nullptr))
                     : FL_METHOD_RESPONSE(fl_method_error_response_new(
                           "open_failed", message.c_str(), nullptr));
    }
  } else if (g_strcmp0(method, "closeWindow") == 0) {
    prism_native_platform_close_window(platform);
    response = FL_METHOD_RESPONSE(fl_method_success_response_new(nullptr));
  } else {
    response = FL_METHOD_RESPONSE(fl_method_not_implemented_response_new());
  }
  fl_method_call_respond(method_call, response, nullptr);
}

}  // namespace

[[maybe_unused]] static void files_channel_cb(
    FlMethodChannel* channel, FlMethodCall* method_call, gpointer user_data) {
  (void)channel;
  handle_files_channel(static_cast<PrismNativePlatform*>(user_data),
                       method_call);
}

[[maybe_unused]] static void system_channel_cb(
    FlMethodChannel* channel, FlMethodCall* method_call, gpointer user_data) {
  (void)channel;
  handle_system_channel(static_cast<PrismNativePlatform*>(user_data),
                        method_call);
}

PrismNativePlatform* prism_native_platform_new(FlBinaryMessenger* messenger,
                                               GtkWindow* window) {
  g_return_val_if_fail(FL_IS_BINARY_MESSENGER(messenger), nullptr);
  g_return_val_if_fail(GTK_IS_WINDOW(window), nullptr);

  PrismNativePlatform* platform = g_new0(PrismNativePlatform, 1);
  platform->window = window;
  platform->files_channel = fl_method_channel_new(
      messenger, kFilesChannelName,
      FL_METHOD_CODEC(fl_standard_method_codec_new()));
  fl_method_channel_set_method_call_handler(
      platform->files_channel, files_channel_cb, platform, nullptr);
  platform->system_channel = fl_method_channel_new(
      messenger, kSystemChannelName,
      FL_METHOD_CODEC(fl_standard_method_codec_new()));
  fl_method_channel_set_method_call_handler(
      platform->system_channel, system_channel_cb, platform, nullptr);
  // `prism/hotkey` lives in its own translation unit: X11 grabs, the
  // Wayland refusal and the filter all need libX11 headers GTK does not
  // expose to the rest of the runner.
  platform->hotkey = prism_hotkey_new(messenger, window);
  return platform;
}

void prism_native_platform_free(PrismNativePlatform* platform) {
  if (platform == nullptr) {
    return;
  }
  if (platform->pending_pick != nullptr) {
    g_autoptr(FlMethodResponse) response = FL_METHOD_RESPONSE(
        fl_method_error_response_new("unavailable", "Window is gone", nullptr));
    fl_method_call_respond(platform->pending_pick, response, nullptr);
    g_object_unref(platform->pending_pick);
  }
  g_clear_object(&platform->files_channel);
  g_clear_object(&platform->system_channel);
  prism_hotkey_free(platform->hotkey);
  g_free(platform);
}

gboolean prism_native_platform_pick_in_flight(PrismNativePlatform* platform) {
  return platform->pending_pick != nullptr;
}

void prism_native_platform_begin_pick(PrismNativePlatform* platform,
                                      FlMethodCall* method_call) {
  platform->pending_pick = FL_METHOD_CALL(g_object_ref(method_call));
}

void prism_native_platform_complete_pick(PrismNativePlatform* platform,
                                         FlValue* files,
                                         const gchar* error_message) {
  FlMethodCall* call = platform->pending_pick;
  platform->pending_pick = nullptr;
  if (call == nullptr) {
    return;
  }
  g_autoptr(FlMethodResponse) response = nullptr;
  if (error_message != nullptr) {
    response = FL_METHOD_RESPONSE(
        fl_method_error_response_new("picker_failed", error_message, nullptr));
  } else {
    // Cancelled is an empty list, exactly like the macOS runner.
    g_autoptr(FlValue) list = files != nullptr ? fl_value_ref(files)
                                               : fl_value_new_list();
    response = FL_METHOD_RESPONSE(fl_method_success_response_new(list));
  }
  fl_method_call_respond(call, response, nullptr);
  g_object_unref(call);
}

void prism_native_platform_close_window(PrismNativePlatform* platform) {
  gtk_window_close(platform->window);
}

gboolean prism_native_platform_install_icon(GtkWindow* window,
                                            const char* icon_path) {
  if (icon_path == nullptr || !g_file_test(icon_path, G_FILE_TEST_IS_REGULAR)) {
    return FALSE;
  }
  GError* error = nullptr;
  const gboolean loaded = gtk_window_set_icon_from_file(window, icon_path, &error);
  if (error != nullptr) {
    g_error_free(error);
  }
  return loaded;
}
