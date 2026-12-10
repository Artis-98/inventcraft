// Loads InventCraftShell.dll the way Explorer does and asks it for a
// thumbnail and a preview of each file named on the command line.
//
//   check.exe InventCraftShell.dll with-picture.icpart [none.icpart]
//
// The first file must give a picture (written beside it as .bmp, to look
// at); the second, which has none, must be refused so Explorer falls back
// to the file's icon.  Exit code 0 when both do as they should.

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <shlwapi.h>
#include <thumbcache.h>
#include <shobjidl.h>
#include <cstdio>
#include <string>

#pragma comment(lib, "shlwapi.lib")
#pragma comment(lib, "ole32.lib")

static const CLSID CLSID_Thumbnail =
    {0x6f2c3b9e, 0x2d1a, 0x4e57, {0x9a, 0x43, 0x1c, 0x8e, 0x5b, 0x7a, 0x1d, 0x01}};
static const CLSID CLSID_Preview =
    {0x6f2c3b9e, 0x2d1a, 0x4e57, {0x9a, 0x43, 0x1c, 0x8e, 0x5b, 0x7a, 0x1d, 0x02}};

typedef HRESULT(__stdcall *GetClassObject)(REFCLSID, REFIID, void **);

static bool save_bmp(HBITMAP bitmap, const std::wstring &path) {
    BITMAP bm;
    if (!GetObject(bitmap, sizeof(bm), &bm))
        return false;
    BITMAPINFOHEADER header = {sizeof(header), bm.bmWidth, -bm.bmHeight, 1, 32,
                               BI_RGB};
    DWORD bytes = bm.bmWidth * 4 * bm.bmHeight;
    BITMAPFILEHEADER file = {0x4d42, (DWORD)(sizeof(file) + sizeof(header) + bytes),
                             0, 0, sizeof(file) + sizeof(header)};
    FILE *out = _wfopen(path.c_str(), L"wb");
    if (!out)
        return false;
    fwrite(&file, sizeof(file), 1, out);
    fwrite(&header, sizeof(header), 1, out);
    fwrite(bm.bmBits, 1, bytes, out);
    fclose(out);
    return true;
}

static HRESULT make(GetClassObject get, REFCLSID clsid, REFIID riid,
                    void **out) {
    IClassFactory *factory = nullptr;
    HRESULT hr = get(clsid, IID_PPV_ARGS(&factory));
    if (FAILED(hr))
        return hr;
    hr = factory->CreateInstance(nullptr, riid, out);
    factory->Release();
    return hr;
}

static int thumbnail(GetClassObject get, const wchar_t *path, bool want,
                     UINT size) {
    IInitializeWithStream *init = nullptr;
    if (FAILED(make(get, CLSID_Thumbnail, IID_PPV_ARGS(&init)))) {
        wprintf(L"FAIL  no thumbnail provider\n");
        return 1;
    }
    IStream *stream = nullptr;
    SHCreateStreamOnFileEx(path, STGM_READ | STGM_SHARE_DENY_NONE, 0, FALSE,
                           nullptr, &stream);
    HRESULT hr = stream ? init->Initialize(stream, STGM_READ) : E_FAIL;
    IThumbnailProvider *thumb = nullptr;
    init->QueryInterface(IID_PPV_ARGS(&thumb));
    HBITMAP bitmap = nullptr;
    WTS_ALPHATYPE alpha = WTSAT_UNKNOWN;
    if (SUCCEEDED(hr) && thumb)
        hr = thumb->GetThumbnail(size, &bitmap, &alpha);
    int failed = 0;
    if (want) {
        BITMAP bm = {};
        if (FAILED(hr) || !bitmap || !GetObject(bitmap, sizeof(bm), &bm)) {
            wprintf(L"FAIL  no thumbnail of %s (0x%08lx)\n", path, hr);
            failed = 1;
        } else if (bm.bmWidth > (LONG)size || bm.bmHeight > (LONG)size ||
                   (bm.bmWidth != (LONG)size && bm.bmHeight != (LONG)size)) {
            wprintf(L"FAIL  thumbnail %ldx%ld does not fit %u\n", bm.bmWidth,
                    bm.bmHeight, size);
            failed = 1;
        } else {
            std::wstring out = std::wstring(path) + L"." +
                               std::to_wstring(size) + L".bmp";
            save_bmp(bitmap, out);
            wprintf(L"PASS  thumbnail %ldx%ld of %s\n", bm.bmWidth,
                    bm.bmHeight, path);
        }
    } else {
        if (SUCCEEDED(hr) && bitmap) {
            wprintf(L"FAIL  a picture made up for %s\n", path);
            failed = 1;
        } else {
            wprintf(L"PASS  no picture claimed for %s\n", path);
        }
    }
    if (bitmap) DeleteObject(bitmap);
    if (thumb) thumb->Release();
    if (stream) stream->Release();
    init->Release();
    return failed;
}

static int preview(GetClassObject get, const wchar_t *path) {
    IInitializeWithStream *init = nullptr;
    if (FAILED(make(get, CLSID_Preview, IID_PPV_ARGS(&init)))) {
        wprintf(L"FAIL  no preview handler\n");
        return 1;
    }
    IStream *stream = nullptr;
    SHCreateStreamOnFileEx(path, STGM_READ | STGM_SHARE_DENY_NONE, 0, FALSE,
                           nullptr, &stream);
    HRESULT hr = stream ? init->Initialize(stream, STGM_READ) : E_FAIL;
    IPreviewHandler *handler = nullptr;
    init->QueryInterface(IID_PPV_ARGS(&handler));
    HWND host = CreateWindowExW(0, L"STATIC", L"host", WS_OVERLAPPEDWINDOW,
                                0, 0, 400, 300, nullptr, nullptr, nullptr,
                                nullptr);
    RECT rc = {0, 0, 400, 300};
    int failed = 0;
    if (SUCCEEDED(hr) && handler) {
        handler->SetWindow(host, &rc);
        hr = handler->DoPreview();
    }
    HWND child = GetWindow(host, GW_CHILD);
    if (FAILED(hr) || !child) {
        wprintf(L"FAIL  no preview of %s (0x%08lx)\n", path, hr);
        failed = 1;
    } else {
        UpdateWindow(child);
        wprintf(L"PASS  preview shown for %s\n", path);
    }
    if (handler) {
        handler->Unload();
        handler->Release();
    }
    DestroyWindow(host);
    if (stream) stream->Release();
    init->Release();
    return failed;
}

int wmain(int argc, wchar_t **argv) {
    if (argc < 3) {
        wprintf(L"check.exe InventCraftShell.dll picture.icpart [none.icpart]\n");
        return 2;
    }
    CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    HMODULE dll = LoadLibraryW(argv[1]);
    if (!dll) {
        wprintf(L"FAIL  cannot load %s\n", argv[1]);
        return 1;
    }
    GetClassObject get = (GetClassObject)GetProcAddress(dll, "DllGetClassObject");
    if (!get || !GetProcAddress(dll, "DllCanUnloadNow")) {
        wprintf(L"FAIL  the COM exports are missing\n");
        return 1;
    }
    int failed = 0;
    failed += thumbnail(get, argv[2], true, 256);
    failed += thumbnail(get, argv[2], true, 96);
    failed += preview(get, argv[2]);
    if (argc > 3)
        failed += thumbnail(get, argv[3], false, 256);
    CoUninitialize();
    wprintf(failed ? L"FAILED\n" : L"ALL PASSED\n");
    return failed ? 1 : 0;
}
