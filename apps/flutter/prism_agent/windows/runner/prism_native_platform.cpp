#include "prism_native_platform.h"

#include <flutter/standard_method_codec.h>
#include <objbase.h>
#include <shellapi.h>
#include <shlobj.h>
#include <shobjidl.h>
#include <wrl/client.h>

#include <cctype>
#include <cstdio>
#include <cstring>
#include <utility>
#include <variant>

namespace prism {

namespace {

// `pack` must outlive `specs`: each COMDLG_FILTERSPEC points into it.
void BuildFilterSpecs(
    const std::vector<std::pair<std::wstring, std::wstring>>& filters,
    std::vector<wchar_t>* pack,
    std::vector<COMDLG_FILTERSPEC>* specs) {
  specs->reserve(filters.size());
  for (size_t index = 0; index < filters.size(); ++index) {
    const std::wstring& label = filters[index].first;
    const std::wstring& pattern = filters[index].second;
    const wchar_t* label_at = pack->data() + pack->size();
    pack->insert(pack->end(), label.c_str(), label.c_str() + label.size());
    pack->push_back(L'\0');
    const wchar_t* pattern_at = pack->data() + pack->size();
    pack->insert(pack->end(), pattern.c_str(), pattern.c_str() + pattern.size());
    pack->push_back(L'\0');
    COMDLG_FILTERSPEC spec;
    spec.pszName = label_at;
    spec.pszSpec = pattern_at;
    specs->push_back(spec);
  }
  pack->reserve(pack->size() + 1);
}

using Microsoft::WRL::ComPtr;

constexpr char kFilesChannelName[] = "prism/files";
constexpr char kSystemChannelName[] = "prism/system";

char LowerAscii(char character) {
  return (character >= 'A' && character <= 'Z')
             ? static_cast<char>(character - 'A' + 'a')
             : character;
}

// One user-visible failure, in words a person can act on: an HRESULT in hex
// tells them nothing.
std::string ExplainHresult(HRESULT hr) {
  if (hr == HRESULT_FROM_WIN32(ERROR_CANCELLED)) {
    return "Диалог выбора закрыт";
  }
  if (hr == E_ACCESSDENIED) {
    return "Нет доступа к выбранному элементу";
  }
  char text[48];
  std::snprintf(text, sizeof(text), "Диалог выбора не открылся (0x%08X)",
                static_cast<unsigned int>(hr));
  return text;
}

}  // namespace

std::wstring Utf8ToWide(const std::string& text) {
  if (text.empty()) {
    return std::wstring();
  }
  const int length = ::MultiByteToWideChar(
      CP_UTF8, 0, text.c_str(), static_cast<int>(text.size()), nullptr, 0);
  if (length <= 0) {
    return std::wstring();
  }
  std::wstring wide(static_cast<size_t>(length), L'\0');
  ::MultiByteToWideChar(CP_UTF8, 0, text.c_str(),
                        static_cast<int>(text.size()), &wide[0], length);
  return wide;
}

std::string WideToUtf8(const std::wstring& text) {
  if (text.empty()) {
    return std::string();
  }
  const int length = ::WideCharToMultiByte(
      CP_UTF8, 0, text.c_str(), static_cast<int>(text.size()), nullptr, 0,
      nullptr, nullptr);
  if (length <= 0) {
    return std::string();
  }
  std::string utf8(static_cast<size_t>(length), '\0');
  ::WideCharToMultiByte(CP_UTF8, 0, text.c_str(),
                        static_cast<int>(text.size()), &utf8[0], length,
                        nullptr, nullptr);
  return utf8;
}

std::string BaseName(const std::string& path) {
  const size_t slash = path.find_last_of("/\\");
  return slash == std::string::npos ? path : path.substr(slash + 1);
}

std::string MimeTypeFor(const std::string& path) {
  const size_t dot = path.find_last_of('.');
  if (dot == std::string::npos) {
    return std::string();
  }
  std::string extension = path.substr(dot + 1);
  for (size_t index = 0; index < extension.size(); ++index) {
    extension[index] = LowerAscii(extension[index]);
  }
  struct Entry {
    const char* extension;
    const char* mime;
  };
  static const Entry known[] = {
      {"png", "image/png"},         {"jpg", "image/jpeg"},
      {"jpeg", "image/jpeg"},       {"gif", "image/gif"},
      {"webp", "image/webp"},       {"txt", "text/plain"},
      {"md", "text/markdown"},      {"csv", "text/csv"},
      {"json", "application/json"}, {"html", "text/html"},
      {"htm", "text/html"},         {"xml", "application/xml"},
      {"yaml", "text/yaml"},        {"yml", "text/yaml"},
      {"toml", "text/plain"},       {"css", "text/css"},
      {"js", "text/javascript"},    {"ts", "text/plain"},
      {"py", "text/x-python"},      {"swift", "text/plain"},
      {"pdf", "application/pdf"},
  };
  for (const Entry& entry : known) {
    if (extension == entry.extension) {
      return entry.mime;
    }
  }
  return std::string();
}

bool ReadPickedFile(const std::wstring& path, PickedFile* out) {
  WIN32_FILE_ATTRIBUTE_DATA attributes{};
  if (!::GetFileAttributesExW(path.c_str(), GetFileExInfoStandard,
                              &attributes)) {
    return false;  // Vanished between pick and read: never report it.
  }
  if ((attributes.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0) {
    return false;
  }
  ULARGE_INTEGER size;
  size.LowPart = attributes.nFileSizeLow;
  size.HighPart = attributes.nFileSizeHigh;
  out->path = WideToUtf8(path);
  out->name = BaseName(out->path);
  out->size = static_cast<int64_t>(size.QuadPart);
  out->mime_type = MimeTypeFor(out->path);
  return !out->name.empty();
}

bool OpenFeedbackEmail(const std::wstring& url, std::string* error) {
  if (url.empty()) {
    if (error != nullptr) {
      *error = "No e-mail address";
    }
    return false;
  }
  const HINSTANCE result = ::ShellExecuteW(nullptr, L"open", url.c_str(),
                                           nullptr, nullptr, SW_SHOWNORMAL);
  // ShellExecuteW returns a value <= 32 on failure; null must be checked
  // first because casting nullptr to an integer is not comparable.
  const INT_PTR code =
      result == nullptr ? 0 : reinterpret_cast<INT_PTR>(result);
  if (code > 32) {
    return true;
  }
  if (error != nullptr) {
    // No `mailto:` handler is the common case on a fresh Windows: say what to
    // do instead of a bare "failed".
    *error = code == SE_ERR_NOASSOC
                 ? "Не найден почтовый клиент — напишите на этот адрес вручную"
                 : "Почтовый клиент не запустился";
  }
  return false;
}

PrismNativePlatform::PrismNativePlatform(flutter::BinaryMessenger* messenger,
                                         HWND window)
    : window_(window) {
  files_channel_.reset(new flutter::MethodChannel<flutter::EncodableValue>(
      messenger, kFilesChannelName,
      &flutter::StandardMethodCodec::GetInstance()));
  files_channel_->SetMethodCallHandler(
      [this](const flutter::MethodCall<flutter::EncodableValue>& call,
             std::unique_ptr<flutter::MethodResult<flutter::EncodableValue>> result) {
        HandleFilesCall(call, std::move(result));
      });

  system_channel_.reset(new flutter::MethodChannel<flutter::EncodableValue>(
      messenger, kSystemChannelName,
      &flutter::StandardMethodCodec::GetInstance()));
  system_channel_->SetMethodCallHandler(
      [this](const flutter::MethodCall<flutter::EncodableValue>& call,
             std::unique_ptr<flutter::MethodResult<flutter::EncodableValue>> result) {
        HandleSystemCall(call, std::move(result));
      });

  // The hotkey window and the channel: one chord at a time, pressed anywhere
  // in Windows, routed back to Dart as `focusComposer`.
  hotkey_.reset(new PrismHotKeyCenter(messenger, window));
}

PrismNativePlatform::~PrismNativePlatform() { Release(); }

void PrismNativePlatform::Release() {
  if (released_) {
    return;
  }
  released_ = true;
  if (hotkey_) {
    hotkey_->Release();
    hotkey_.reset();
  }
  if (files_channel_) {
    files_channel_->SetMethodCallHandler(nullptr);
    files_channel_.reset();
  }
  if (system_channel_) {
    system_channel_->SetMethodCallHandler(nullptr);
    system_channel_.reset();
  }
}

bool PrismNativePlatform::HandleWindowMessage(HWND /*hwnd*/, UINT message,
                                              WPARAM wparam, LPARAM /*lparam*/) {
  // WM_HOTKEY is posted to the thread, not to the window that asked for it,
  // so it normally reaches the hotkey window's own procedure. Listening on
  // the Flutter window as well makes the shortcut work even when Windows
  // routes the message to the foreground window instead.
  if (message != WM_HOTKEY || !hotkey_) {
    return false;
  }
  return hotkey_->HandleHotKey(wparam);
}

void PrismNativePlatform::HandleFilesCall(
    const flutter::MethodCall<flutter::EncodableValue>& call,
    std::unique_ptr<flutter::MethodResult<flutter::EncodableValue>> result) {
  const std::string& method = call.method_name();
  if (method != "pickFiles" && method != "pickDirectory") {
    result->NotImplemented();
    return;
  }
  {
    std::lock_guard<std::mutex> lock(pick_mutex_);
    if (pick_open_) {
      result->Error("busy", "The picker is already open");
      return;
    }
    pick_open_ = true;
  }
  // The dialog is modal: it blocks this thread like any Win32 dialog until
  // the person answers, and the answer goes back on this same call.
  PresentPicker(method == "pickDirectory", std::move(result));
}

void PrismNativePlatform::HandleSystemCall(
    const flutter::MethodCall<flutter::EncodableValue>& call,
    std::unique_ptr<flutter::MethodResult<flutter::EncodableValue>> result) {
  const std::string& method = call.method_name();
  if (method == "openFeedbackEmail") {
    std::string url;
    const flutter::EncodableValue* arguments = call.arguments();
    if (arguments != nullptr &&
        std::holds_alternative<std::string>(*arguments)) {
      url = std::get<std::string>(*arguments);
    }
    if (url.empty()) {
      result->Error("bad_address", "No e-mail address");
      return;
    }
    std::string error;
    if (OpenFeedbackEmail(Utf8ToWide(url), &error)) {
      result->Success();
    } else {
      result->Error("open_failed", error);
    }
    return;
  }
  if (method == "closeWindow") {
    if (window_ != nullptr) {
      ::PostMessageW(window_, WM_CLOSE, 0, 0);
    }
    result->Success();
    return;
  }
  result->NotImplemented();
}

void PrismNativePlatform::PresentPicker(
    bool folder,
    std::unique_ptr<flutter::MethodResult<flutter::EncodableValue>> result) {
  // main.cpp already put this thread in an STA; asking again only increments
  // the count, and the CoUninitialize below keeps it balanced.
  const HRESULT init =
      ::CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
  const bool com_owned = SUCCEEDED(init);

  ComPtr<IFileOpenDialog> dialog;
  HRESULT hr = ::CoCreateInstance(CLSID_FileOpenDialog, nullptr,
                                  CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&dialog));
  if (SUCCEEDED(hr) && !dialog) {
    hr = E_POINTER;
  }

  // Cancelled is an empty list for files and an empty string for a folder —
  // what the Dart side turns into `AttachmentPickResult.cancelled` /
  // `DirectoryPickResult.cancelled`, exactly like the other two runners.
  std::string folder_path;
  flutter::EncodableList rows;
  std::string error;
  bool cancelled = false;
  if (FAILED(hr)) {
    error = ExplainHresult(hr);
  } else {
    FILEOPENDIALOGOPTIONS options = 0;
    dialog->GetOptions(&options);
    if (folder) {
      options = static_cast<FILEOPENDIALOGOPTIONS>(
          (options | FOS_PICKFOLDERS) & ~FOS_ALLOWMULTISELECT);
    } else {
      options = static_cast<FILEOPENDIALOGOPTIONS>(
          (options | FOS_ALLOWMULTISELECT | FOS_FORCEFILESYSTEM) &
          ~FOS_PICKFOLDERS);
    }
    dialog->SetOptions(options);
    dialog->SetTitle(folder ? L"Выберите папку с ядром Prism"
                            : L"Выберите файлы");

    if (!folder) {
      std::vector<std::pair<std::wstring, std::wstring>> filters;
      filters.emplace_back(
          L"Все поддерживаемые файлы",
          L"*.png;*.jpg;*.jpeg;*.gif;*.webp;*.txt;*.md;*.csv;*.json;*.html;"
          L"*.htm;*.xml;*.yaml;*.yml;*.toml;*.ini;*.log;*.py;*.swift;*.js;"
          L"*.jsx;*.ts;*.tsx;*.c;*.h;*.cc;*.cpp;*.hpp;*.rs;*.go;*.java;*.kt;"
          L"*.sh;*.sql;*.css");
      filters.emplace_back(L"Изображения",
                           L"*.png;*.jpg;*.jpeg;*.gif;*.webp");
      filters.emplace_back(L"Текстовые документы", L"*.txt;*.md;*.csv;*.json");
      filters.emplace_back(L"Все файлы", L"*.*");
      std::vector<wchar_t> pack;
      std::vector<COMDLG_FILTERSPEC> specs;
      BuildFilterSpecs(filters, &pack, &specs);
      // The pack holds every label and pattern with its NUL; the specs keep
      // pointers into it, so the two live until the dialog closes.
      dialog->SetFileTypes(static_cast<UINT>(specs.size()), specs.data());
      dialog->SetFileTypeIndex(1);
    }

    hr = dialog->Show(window_);
    ComPtr<IShellItemArray> items;
    if (hr == HRESULT_FROM_WIN32(ERROR_CANCELLED)) {
      cancelled = true;
    } else if (SUCCEEDED(hr)) {
      hr = dialog->GetResults(&items);
      if (SUCCEEDED(hr) && !items) {
        hr = E_POINTER;
      }
      if (SUCCEEDED(hr)) {
        if (folder) {
          ComPtr<IShellItem> item;
          if (SUCCEEDED(items->GetItemAt(0, &item)) && item) {
            PWSTR raw = nullptr;
            if (SUCCEEDED(item->GetDisplayName(SIGDN_FILESYSPATH, &raw)) &&
                raw != nullptr) {
              folder_path = WideToUtf8(raw);
              ::CoTaskMemFree(raw);
            }
          }
          if (folder_path.empty()) {
            error = "Не удалось прочитать путь к папке";
          }
        } else {
          DWORD count = 0;
          items->GetCount(&count);
          for (DWORD index = 0; index < count; ++index) {
            ComPtr<IShellItem> item;
            if (FAILED(items->GetItemAt(index, &item)) || !item) {
              continue;
            }
            PWSTR raw = nullptr;
            if (FAILED(item->GetDisplayName(SIGDN_FILESYSPATH, &raw)) ||
                raw == nullptr) {
              continue;
            }
            PickedFile file;
            if (ReadPickedFile(raw, &file)) {
              flutter::EncodableMap row;
              row[flutter::EncodableValue("path")] = flutter::EncodableValue(file.path);
              row[flutter::EncodableValue("name")] = flutter::EncodableValue(file.name);
              row[flutter::EncodableValue("size")] = flutter::EncodableValue(file.size);
              row[flutter::EncodableValue("mime_type")] = flutter::EncodableValue(file.mime_type);
              rows.push_back(flutter::EncodableValue(row));
            }
            ::CoTaskMemFree(raw);
          }
        }
      }
    } else {
      error = ExplainHresult(hr);
    }
  }

  if (com_owned) {
    ::CoUninitialize();
  }
  {
    std::lock_guard<std::mutex> lock(pick_mutex_);
    pick_open_ = false;
  }
  if (!error.empty()) {
    result->Error("picker_failed", error);
  } else if (cancelled) {
    // An empty answer for both kinds: Dart reads an empty list and an empty
    // string as "the person closed the dialog".
    result->Success(folder ? flutter::EncodableValue(flutter::EncodableList())
                           : flutter::EncodableValue(std::string()));
  } else if (folder) {
    result->Success(flutter::EncodableValue(folder_path));
  } else {
    result->Success(flutter::EncodableValue(rows));
  }
}

}  // namespace prism
