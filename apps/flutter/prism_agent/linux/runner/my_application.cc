#include "my_application.h"

#include <flutter_linux/flutter_linux.h>

#include "flutter/generated_plugin_registrant.h"
#include "prism_native_platform.h"

struct _MyApplication {
  GtkApplication parent_instance;
  char** dart_entrypoint_arguments;
  PrismNativePlatform* native_platform;
};

G_DEFINE_TYPE(MyApplication, my_application, GTK_TYPE_APPLICATION)

// The reference opens at 1180 × 760 with a 980 × 620 floor
// (`App.swift:189–190`, `PrismWindowControl.swift:161–164`) — the same numbers
// `lib/core/window_layout.dart` documents for macOS. A small display can still
// hand back less than the default, so both are requested explicitly.
enum PrismWindowGeometry {
  kPrismDefaultWidth = 1180,
  kPrismDefaultHeight = 760,
  kPrismMinimumWidth = 980,
  kPrismMinimumHeight = 620,
};

// Called when first Flutter frame received.
static void first_frame_cb(MyApplication* self, FlView* view) {
  gtk_widget_show(gtk_widget_get_toplevel(GTK_WIDGET(view)));
}

// Icon shipped with the bundle: `linux/runner/CMakeLists.txt` copies
// `assets/app_icon.png` next to the executable at build time, so both the build
// tree and an installed bundle find it. A missing icon only means the window
// keeps the theme default, so every failure here is silent.
static void install_window_icon(GtkWindow* window) {
  g_autofree gchar* exe_path = g_file_read_link("/proc/self/exe", nullptr);
  g_autofree gchar* exe_dir =
      exe_path != nullptr ? g_path_get_dirname(exe_path) : nullptr;
  const char* candidates[] = {
      "data/flutter_assets/assets/app_icon.png",
      "app_icon.png",
      nullptr,
  };
  for (int index = 0; exe_dir != nullptr && candidates[index] != nullptr;
       ++index) {
    g_autofree gchar* path =
        g_build_filename(exe_dir, candidates[index], nullptr);
    if (prism_native_platform_install_icon(window, path)) {
      return;
    }
  }
}

// Implements GApplication::activate.
static void my_application_activate(GApplication* application) {
  MyApplication* self = MY_APPLICATION(application);

  GtkWindow* window =
      GTK_WINDOW(gtk_application_window_new(GTK_APPLICATION(application)));
  gtk_window_set_default_size(window, kPrismDefaultWidth, kPrismDefaultHeight);
  // Both values come from the same constants the default size uses, so a
  // future geometry change cannot update one and leave the other stale.
  GdkGeometry geometry = {};
  geometry.min_width = kPrismMinimumWidth;
  geometry.min_height = kPrismMinimumHeight;
  gtk_window_set_geometry_hints(window, nullptr, &geometry, GDK_HINT_MIN_SIZE);
  install_window_icon(window);

  // If you want to use a header bar, uncomment the following lines.
  // Header bars are commonly used in GNOME based desktop environments and
  // allow additional widgets to be added to the title bar.
  // See https://docs.gtk.org/gtk3/class.HeaderBar.html
  // GtkHeaderBar* header_bar = GTK_HEADER_BAR(gtk_header_bar_new());
  // gtk_widget_show(GTK_WIDGET(header_bar));
  // gtk_header_bar_set_show_close_button(header_bar, TRUE);
  // gtk_window_set_titlebar(window, GTK_WIDGET(header_bar));

  gtk_window_set_title(window, "Prism Agent 0.1.11.12 (build 318)");

  g_autoptr(FlDartProject) project = fl_dart_project_new();
  fl_dart_project_set_dart_entrypoint_arguments(
      project, self->dart_entrypoint_arguments);

  FlView* view = fl_view_new(project);
  GdkRGBA background_color;
  // Background defaults to black, override it here if necessary, e.g. #00000000
  // for transparent.
  gdk_rgba_parse(&background_color, "#000000");
  fl_view_set_background_color(view, &background_color);
  gtk_widget_show(GTK_WIDGET(view));
  gtk_container_add(GTK_CONTAINER(window), GTK_WIDGET(view));

  // Show the window when Flutter renders.
  // Requires the view to be realized so we can start rendering.
  g_signal_connect_swapped(view, "first-frame", G_CALLBACK(first_frame_cb),
                           self);
  gtk_widget_realize(GTK_WIDGET(view));

  fl_register_plugins(FL_PLUGIN_REGISTRY(view));

  // Register `prism/files` and `prism/system` on the view's engine — the same
  // messenger the Dart isolate uses, exactly like
  // `flutterViewController.engine` on macOS.
  self->native_platform = prism_native_platform_new(
      fl_engine_get_binary_messenger(fl_view_get_engine(view)), window);

  gtk_widget_grab_focus(GTK_WIDGET(view));
}

// Implements GApplication::local_command_line.
static gboolean my_application_local_command_line(GApplication* application,
                                                  gchar*** arguments,
                                                  int* exit_status) {
  MyApplication* self = MY_APPLICATION(application);
  // Strip out the first argument as it is the binary name.
  self->dart_entrypoint_arguments = g_strdupv(*arguments + 1);

  g_autoptr(GError) error = nullptr;
  if (!g_application_register(application, nullptr, &error)) {
    g_warning("Failed to register: %s", error->message);
    *exit_status = 1;
    return TRUE;
  }

  g_application_activate(application);
  *exit_status = 0;

  return TRUE;
}

// Implements GApplication::startup.
static void my_application_startup(GApplication* application) {
  // The name the desktop environment shows (task switcher, notification
  // summaries); GTK 3 reads the GLib-level name, and the template left the
  // "app.flutter" default.
  g_set_application_name("Prism Agent");

  G_APPLICATION_CLASS(my_application_parent_class)->startup(application);
}

// Implements GApplication::shutdown.
static void my_application_shutdown(GApplication* application) {
  MyApplication* self = MY_APPLICATION(application);
  prism_native_platform_free(self->native_platform);
  self->native_platform = nullptr;

  G_APPLICATION_CLASS(my_application_parent_class)->shutdown(application);
}

// Implements GObject::dispose.
static void my_application_dispose(GObject* object) {
  MyApplication* self = MY_APPLICATION(object);
  // shutdown() normally ran already; this covers a failed registration.
  prism_native_platform_free(self->native_platform);
  self->native_platform = nullptr;
  g_clear_pointer(&self->dart_entrypoint_arguments, g_strfreev);
  G_OBJECT_CLASS(my_application_parent_class)->dispose(object);
}

static void my_application_class_init(MyApplicationClass* klass) {
  G_APPLICATION_CLASS(klass)->activate = my_application_activate;
  G_APPLICATION_CLASS(klass)->local_command_line =
      my_application_local_command_line;
  G_APPLICATION_CLASS(klass)->startup = my_application_startup;
  G_APPLICATION_CLASS(klass)->shutdown = my_application_shutdown;
  G_OBJECT_CLASS(klass)->dispose = my_application_dispose;
}

static void my_application_init(MyApplication* self) {}

MyApplication* my_application_new() {
  // Set the program name to the application ID, which helps various systems
  // like GTK and desktop environments map this running application to its
  // corresponding .desktop file. This ensures better integration by allowing
  // the application to be recognized beyond its binary name.
  g_set_prgname(APPLICATION_ID);

  return MY_APPLICATION(g_object_new(my_application_get_type(),
                                     "application-id", APPLICATION_ID, "flags",
                                     G_APPLICATION_NON_UNIQUE, nullptr));
}
