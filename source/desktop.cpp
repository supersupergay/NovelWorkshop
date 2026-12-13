// One WebView2 window, owned by the Python main thread for the whole session.
#undef _WIN32_WINNT
#define _WIN32_WINNT 0x0A00
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <shellapi.h>
#include <objbase.h>
#include <rpcndr.h>
#ifdef __MINGW32__
// Keep the SDK's interface IDs when compiling with Clang and MinGW headers.
#undef MIDL_INTERFACE
#undef __uuidof
#define MIDL_INTERFACE(id) struct __declspec(uuid(id))
#endif
#include <WebView2.h>

namespace {
constexpr UINT StartupFailed = WM_APP + 1;
constexpr UINT CloseChecked = WM_APP + 2;
constexpr UINT_PTR CloseTimer = 1;
constexpr wchar_t Title[] = L"长篇工坊 v1.2";
struct Placement {
    RECT normal;
    BOOL maximized;
    wchar_t closeMessage[512];
};
using CheckSession = BOOL (WINAPI *)(LPCWSTR);
Placement* placement;
CheckSession checkSession;
HWND window;
LPCWSTR address;
ICoreWebView2Controller* controller;
ICoreWebView2* view;
bool checkingClose;
bool lastMaximized;
HRESULT result;

void fitAxis(LONG& start, LONG& end, LONG origin, LONG available) {
    LONG size = end - start;
    if (size > available) size = available;
    if (start < origin) start = origin;
    if (start + size > origin + available) start = origin + available - size;
    end = start + size;
}

void showWindow() {
    const RECT& rect = placement->normal;
    if (rect.right <= rect.left || rect.bottom <= rect.top) {
        ShowWindow(window, SW_SHOWNORMAL);
        return;
    }
    // Get/SetWindowPlacement both use workspace coordinates, including taskbar offsets.
    WINDOWPLACEMENT saved = {};
    saved.length = sizeof(saved);
    saved.showCmd = placement->maximized ? SW_SHOWMAXIMIZED : SW_SHOWNORMAL;
    saved.rcNormalPosition = rect;
    HMONITOR monitor = MonitorFromRect(&rect, MONITOR_DEFAULTTONEAREST);
    MONITORINFO info = {};
    info.cbSize = sizeof(info);
    if (GetMonitorInfoW(monitor, &info)) {
        const RECT& work = info.rcWork;
        RECT& normal = saved.rcNormalPosition;
        fitAxis(normal.left, normal.right, info.rcMonitor.left, work.right - work.left);
        fitAxis(normal.top, normal.bottom, info.rcMonitor.top, work.bottom - work.top);
    }
    if (!SetWindowPlacement(window, &saved)) ShowWindow(window, SW_SHOWNORMAL);
}

void rememberWindow(HWND hwnd) {
    WINDOWPLACEMENT current = {};
    current.length = sizeof(current);
    if (GetWindowPlacement(hwnd, &current)) {
        placement->normal = current.rcNormalPosition;
        placement->maximized = current.showCmd == SW_SHOWMAXIMIZED ||
            (IsIconic(hwnd) && lastMaximized);
    }
}

// The callback objects have static lifetime, including during COM shutdown.
template<class Interface>
struct Callback : Interface {
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID id, void** out) override {
        if (!out) return E_POINTER;
        *out = nullptr;
        if (!IsEqualIID(id, IID_IUnknown) && !IsEqualIID(id, __uuidof(Interface)))
            return E_NOINTERFACE;
        *out = static_cast<Interface*>(this);
        AddRef();
        return S_OK;
    }
    ULONG STDMETHODCALLTYPE AddRef() override { return 2; }
    ULONG STDMETHODCALLTYPE Release() override { return 1; }
};

void failed(HRESULT hr) {
    if (window) PostMessageW(window, StartupFailed, FAILED(hr) ? hr : E_FAIL, 0);
}

void resize() {
    RECT bounds;
    if (controller && GetClientRect(window, &bounds)) controller->put_Bounds(bounds);
}

struct Navigation : Callback<ICoreWebView2NavigationStartingEventHandler> {
    HRESULT STDMETHODCALLTYPE Invoke(ICoreWebView2*, ICoreWebView2NavigationStartingEventArgs* args) override {
        LPWSTR uri = nullptr;
        args->get_Uri(&uri);
        const size_t length = wcslen(address);
        bool local = uri && wcsncmp(uri, address, length) == 0 &&
                     (!uri[length] || uri[length] == L'#' || wcsncmp(uri + length, L"export?", 7) == 0);
        if (!local) args->put_Cancel(TRUE);
        CoTaskMemFree(uri);
        return S_OK;
    }
} navigation;

struct NewWindow : Callback<ICoreWebView2NewWindowRequestedEventHandler> {
    HRESULT STDMETHODCALLTYPE Invoke(ICoreWebView2*, ICoreWebView2NewWindowRequestedEventArgs* args) override {
        args->put_Handled(TRUE);
        BOOL clicked = FALSE;
        LPWSTR uri = nullptr;
        args->get_IsUserInitiated(&clicked);
        args->get_Uri(&uri);
        if (clicked && uri && (!wcscmp(uri, L"https://github.com/supersupergay/NovelWorkshop") ||
                               !wcscmp(uri, L"https://github.com/supersupergay/NovelWorkshop/releases")))
            ShellExecuteW(window, L"open", uri, nullptr, nullptr, SW_SHOWNORMAL);
        CoTaskMemFree(uri);
        return S_OK;
    }
} newWindow;

struct ControllerReady : Callback<ICoreWebView2CreateCoreWebView2ControllerCompletedHandler> {
    HRESULT STDMETHODCALLTYPE Invoke(HRESULT hr, ICoreWebView2Controller* created) override {
        if (!window) return S_OK;
        if (FAILED(hr) || !created) {
            failed(hr);
            return S_OK;
        }
        controller = created;
        controller->AddRef();
        resize();
        EventRegistrationToken token;
        hr = controller->get_CoreWebView2(&view);
        if (SUCCEEDED(hr)) hr = view->add_NavigationStarting(&navigation, &token);
        if (SUCCEEDED(hr)) hr = view->add_NewWindowRequested(&newWindow, &token);
        if (SUCCEEDED(hr)) hr = controller->put_IsVisible(TRUE);
        if (SUCCEEDED(hr)) hr = view->Navigate(address);
        if (FAILED(hr)) failed(hr);
        else controller->MoveFocus(COREWEBVIEW2_MOVE_FOCUS_REASON_PROGRAMMATIC);
        return S_OK;
    }
} controllerReady;

struct EnvironmentReady : Callback<ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler> {
    HRESULT STDMETHODCALLTYPE Invoke(HRESULT hr, ICoreWebView2Environment* environment) override {
        if (!window) return S_OK;
        if (SUCCEEDED(hr) && environment)
            hr = environment->CreateCoreWebView2Controller(window, &controllerReady);
        if (FAILED(hr) || !environment) failed(hr);
        return S_OK;
    }
} environmentReady;

struct CloseCheck : Callback<ICoreWebView2ExecuteScriptCompletedHandler> {
    HRESULT STDMETHODCALLTYPE Invoke(HRESULT hr, LPCWSTR json) override {
        // Run modal UI outside the WebView2 callback to avoid reentrancy.
        if (window && checkingClose) {
            bool clean = SUCCEEDED(hr) && json && !checkSession(json);
            PostMessageW(window, CloseChecked, clean, 0);
        }
        return S_OK;
    }
} closeCheck;

LRESULT CALLBACK windowProcedure(HWND hwnd, UINT message, WPARAM wParam, LPARAM lParam) {
    switch (message) {
    case WM_SIZE:
        if (wParam != SIZE_MINIMIZED) lastMaximized = IsZoomed(hwnd);
        if (controller) {
            controller->put_IsVisible(wParam != SIZE_MINIMIZED);
            if (wParam != SIZE_MINIMIZED) resize();
        }
        return 0;
    case WM_MOVE:
        if (controller) controller->NotifyParentWindowPositionChanged();
        return 0;
    case WM_DPICHANGED: {
        auto rect = reinterpret_cast<RECT*>(lParam);
        SetWindowPos(hwnd, nullptr, rect->left, rect->top, rect->right - rect->left,
                     rect->bottom - rect->top, SWP_NOZORDER | SWP_NOACTIVATE);
        return 0;
    }
    case WM_SETFOCUS:
        if (controller && !checkingClose)
            controller->MoveFocus(COREWEBVIEW2_MOVE_FOCUS_REASON_PROGRAMMATIC);
        return 0;
    case StartupFailed:
        result = static_cast<HRESULT>(wParam);
        DestroyWindow(hwnd);
        return 0;
    case WM_CLOSE:
        if (checkingClose) return 0;
        if (!view) {
            DestroyWindow(hwnd);
            return 0;
        }
        placement->closeMessage[0] = 0;
        checkingClose = true;
        EnableWindow(hwnd, FALSE);
        SetTimer(hwnd, CloseTimer, 5000, nullptr);
        if (FAILED(view->ExecuteScript(L"desktopCloseState()", &closeCheck)))
            PostMessageW(hwnd, CloseChecked, FALSE, 0);
        return 0;
    case WM_TIMER:
        if (wParam != CloseTimer) break;
        wParam = FALSE;
        [[fallthrough]];
    case CloseChecked:
        if (!checkingClose) return 0;
        KillTimer(hwnd, CloseTimer);
        EnableWindow(hwnd, TRUE);
        if (wParam || MessageBoxW(hwnd, placement->closeMessage[0] ? placement->closeMessage :
                                 L"可能有未保存的内容或正在进行的任务。仍要退出长篇工坊吗？",
                                 Title, MB_YESNO | MB_DEFBUTTON2 | MB_ICONWARNING) == IDYES) {
            rememberWindow(hwnd);
            DestroyWindow(hwnd);
        }
        checkingClose = false;
        return 0;
    case WM_DESTROY:
        window = nullptr;
        if (controller) controller->Close();
        if (view) view->Release();
        if (controller) controller->Release();
        view = nullptr;
        controller = nullptr;
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(hwnd, message, wParam, lParam);
}
} // namespace

extern "C" __declspec(dllexport) HRESULT WINAPI RunWorkshop(
        LPCWSTR url, LPCWSTR profile, LPCWSTR icon, Placement* bounds, CheckSession onCheck) {
    address = url;
    placement = bounds;
    checkSession = onCheck;
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    HRESULT hr = CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    if (FAILED(hr)) return hr;
    WNDCLASSW wc = {};
    wc.hInstance = GetModuleHandleW(nullptr);
    wc.lpfnWndProc = windowProcedure;
    wc.lpszClassName = L"NovelWorkshopDesktop";
    wc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
    wc.hbrBackground = (HBRUSH)(COLOR_WINDOW + 1);
    wc.hIcon = (HICON)LoadImageW(nullptr, icon, IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE);
    if (RegisterClassW(&wc))
        window = CreateWindowW(wc.lpszClassName, Title, WS_OVERLAPPEDWINDOW | WS_CLIPCHILDREN,
                               CW_USEDEFAULT, CW_USEDEFAULT, CW_USEDEFAULT, CW_USEDEFAULT,
                               nullptr, nullptr, wc.hInstance, nullptr);
    if (!window) result = HRESULT_FROM_WIN32(GetLastError());
    else {
        showWindow();
        hr = CreateCoreWebView2EnvironmentWithOptions(nullptr, profile, nullptr, &environmentReady);
        if (FAILED(hr)) failed(hr);
        MSG msg;
        while (GetMessageW(&msg, nullptr, 0, 0) > 0) {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
    }
    UnregisterClassW(wc.lpszClassName, wc.hInstance);
    if (wc.hIcon) DestroyIcon(wc.hIcon);
    CoUninitialize();
    return result;
}
