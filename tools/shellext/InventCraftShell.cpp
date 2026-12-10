// InventCraft's pictures in Windows Explorer: a thumbnail provider, for
// Large icons and the like, and a preview handler, for the preview pane.
//
// Every InventCraft document (.icpart .icasm .icdraw .iccam) is a ZIP
// archive with a thumbnail.png in it, rendered at save time and stored
// uncompressed.  This finds that entry, decodes it with WIC, and hands it to
// Explorer.  Nothing else in the file is read and nothing is ever written.
//
// It is registered for the current user only, by InventCraft itself
// (inventcraft/ui/winassoc.py), with the CLSIDs below.  Built by
// .github/workflows/shellext.yml; the DLL lives in
// inventcraft/ui/assets/shell/.

#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <shlwapi.h>
#include <thumbcache.h>
#include <shobjidl.h>
#include <wincodec.h>
#include <new>
#include <vector>
#include <string>

#pragma comment(lib, "shlwapi.lib")
#pragma comment(lib, "windowscodecs.lib")
#pragma comment(lib, "msimg32.lib")

// {6F2C3B9E-2D1A-4E57-9A43-1C8E5B7A1D01}
static const CLSID CLSID_Thumbnail =
    {0x6f2c3b9e, 0x2d1a, 0x4e57, {0x9a, 0x43, 0x1c, 0x8e, 0x5b, 0x7a, 0x1d, 0x01}};
// {6F2C3B9E-2D1A-4E57-9A43-1C8E5B7A1D02}
static const CLSID CLSID_Preview =
    {0x6f2c3b9e, 0x2d1a, 0x4e57, {0x9a, 0x43, 0x1c, 0x8e, 0x5b, 0x7a, 0x1d, 0x02}};

static long g_objects = 0;
static long g_locks = 0;
static HINSTANCE g_module = nullptr;

// ------------------------------------------------------------------ reading

static unsigned u16(const BYTE *p) { return p[0] | (p[1] << 8); }
static unsigned u32(const BYTE *p) {
    return p[0] | (p[1] << 8) | (p[2] << 16) | ((unsigned)p[3] << 24);
}

// ``len`` bytes of the stream from ``at``, all of them or nothing.
static bool read_at(IStream *stream, ULONGLONG at, size_t len,
                    std::vector<BYTE> &out) {
    out.resize(len);
    LARGE_INTEGER to;
    to.QuadPart = (LONGLONG)at;
    if (FAILED(stream->Seek(to, STREAM_SEEK_SET, nullptr)))
        return false;
    size_t done = 0;
    while (done < len) {
        ULONG got = 0;
        ULONG want = (ULONG)std::min<size_t>(len - done, 1 << 20);
        HRESULT hr = stream->Read(out.data() + done, want, &got);
        if (FAILED(hr) || got == 0)
            return false;
        done += got;
    }
    return true;
}

// The picture alone out of a document, without reading the rest of it:
// the archive's directory from the end of the file, then thumbnail.png.
// This runs inside Explorer, so it reads only what it needs, and an
// assembly of hundreds of megabytes costs a few kilobytes.
bool read_thumbnail(IStream *stream, std::vector<BYTE> &png) {
    STATSTG stat = {};
    if (FAILED(stream->Stat(&stat, STATFLAG_NONAME)))
        return false;
    const ULONGLONG size = stat.cbSize.QuadPart;
    if (size < 22)
        return false;
    size_t tail = (size_t)std::min<ULONGLONG>(size, 22 + 65535);
    std::vector<BYTE> end;
    if (!read_at(stream, size - tail, tail, end))
        return false;
    size_t eocd = (size_t)-1;
    for (size_t i = tail - 22 + 1; i-- > 0;) {
        if (u32(&end[i]) == 0x06054b50) {
            eocd = i;
            break;
        }
    }
    if (eocd == (size_t)-1)
        return false;
    unsigned entries = u16(&end[eocd + 10]);
    size_t dir_size = u32(&end[eocd + 12]);
    ULONGLONG dir_at = u32(&end[eocd + 16]);
    if (dir_size > (16u << 20) || dir_at + dir_size > size)
        return false;
    std::vector<BYTE> dir;
    if (!read_at(stream, dir_at, dir_size, dir))
        return false;
    static const char wanted[] = "thumbnail.png";
    const size_t wanted_len = sizeof(wanted) - 1;
    size_t at = 0;
    for (unsigned e = 0; e < entries; ++e) {
        if (at + 46 > dir_size || u32(&dir[at]) != 0x02014b50)
            return false;
        unsigned method = u16(&dir[at + 10]);
        size_t csize = u32(&dir[at + 20]);
        size_t name_len = u16(&dir[at + 28]);
        size_t extra_len = u16(&dir[at + 30]);
        size_t comment_len = u16(&dir[at + 32]);
        ULONGLONG local = u32(&dir[at + 42]);
        if (at + 46 + name_len > dir_size)
            return false;
        if (name_len == wanted_len &&
            memcmp(&dir[at + 46], wanted, wanted_len) == 0) {
            if (method != 0 || csize == 0 || csize > (32u << 20))
                return false;
            std::vector<BYTE> head;
            if (!read_at(stream, local, 30, head) ||
                u32(&head[0]) != 0x04034b50)
                return false;
            ULONGLONG start = local + 30 + u16(&head[26]) + u16(&head[28]);
            if (start + csize > size)
                return false;
            return read_at(stream, start, csize, png);
        }
        at += 46 + name_len + extra_len + comment_len;
    }
    return false;
}

// A PNG decoded and fitted inside size x size, as a 32 bit top-down DIB
// with premultiplied alpha, the form Explorer wants.
HBITMAP png_bitmap(const BYTE *png, size_t len, UINT size, UINT *w_out,
                   UINT *h_out) {
    HBITMAP result = nullptr;
    IWICImagingFactory *factory = nullptr;
    IStream *memory = nullptr;
    IWICBitmapDecoder *decoder = nullptr;
    IWICBitmapFrameDecode *frame = nullptr;
    IWICBitmapScaler *scaler = nullptr;
    IWICFormatConverter *converter = nullptr;
    UINT w = 0, h = 0;
    do {
        if (FAILED(CoCreateInstance(CLSID_WICImagingFactory, nullptr,
                                    CLSCTX_INPROC_SERVER,
                                    IID_PPV_ARGS(&factory))))
            break;
        memory = SHCreateMemStream(png, (UINT)len);
        if (!memory)
            break;
        if (FAILED(factory->CreateDecoderFromStream(
                memory, nullptr, WICDecodeMetadataCacheOnDemand, &decoder)))
            break;
        if (FAILED(decoder->GetFrame(0, &frame)))
            break;
        if (FAILED(frame->GetSize(&w, &h)) || !w || !h)
            break;
        UINT tw = w, th = h;
        if (size && (w > size || h > size)) {
            if (w >= h) {
                tw = size;
                th = std::max<UINT>(1, (UINT)((double)h * size / w + 0.5));
            } else {
                th = size;
                tw = std::max<UINT>(1, (UINT)((double)w * size / h + 0.5));
            }
        }
        IWICBitmapSource *source = frame;
        if (tw != w || th != h) {
            if (FAILED(factory->CreateBitmapScaler(&scaler)) ||
                FAILED(scaler->Initialize(frame, tw, th,
                                          WICBitmapInterpolationModeFant)))
                break;
            source = scaler;
        }
        if (FAILED(factory->CreateFormatConverter(&converter)) ||
            FAILED(converter->Initialize(source, GUID_WICPixelFormat32bppPBGRA,
                                         WICBitmapDitherTypeNone, nullptr, 0.0,
                                         WICBitmapPaletteTypeCustom)))
            break;
        BITMAPINFO info = {};
        info.bmiHeader.biSize = sizeof(info.bmiHeader);
        info.bmiHeader.biWidth = (LONG)tw;
        info.bmiHeader.biHeight = -(LONG)th;
        info.bmiHeader.biPlanes = 1;
        info.bmiHeader.biBitCount = 32;
        info.bmiHeader.biCompression = BI_RGB;
        void *bits = nullptr;
        HBITMAP dib = CreateDIBSection(nullptr, &info, DIB_RGB_COLORS, &bits,
                                       nullptr, 0);
        if (!dib)
            break;
        if (FAILED(converter->CopyPixels(nullptr, tw * 4, tw * th * 4,
                                         (BYTE *)bits))) {
            DeleteObject(dib);
            break;
        }
        result = dib;
        if (w_out) *w_out = tw;
        if (h_out) *h_out = th;
    } while (false);
    if (converter) converter->Release();
    if (scaler) scaler->Release();
    if (frame) frame->Release();
    if (decoder) decoder->Release();
    if (memory) memory->Release();
    if (factory) factory->Release();
    return result;
}

// ----------------------------------------------------- thumbnail provider

class Thumbnail : public IInitializeWithStream, public IThumbnailProvider {
    long refs_ = 1;
    std::vector<BYTE> png_;
    bool ready_ = false;

  public:
    Thumbnail() { InterlockedIncrement(&g_objects); }
    virtual ~Thumbnail() { InterlockedDecrement(&g_objects); }

    IFACEMETHODIMP QueryInterface(REFIID riid, void **ppv) override {
        static const QITAB table[] = {
            QITABENT(Thumbnail, IInitializeWithStream),
            QITABENT(Thumbnail, IThumbnailProvider),
            {nullptr, 0}};
        return QISearch(this, table, riid, ppv);
    }
    IFACEMETHODIMP_(ULONG) AddRef() override {
        return InterlockedIncrement(&refs_);
    }
    IFACEMETHODIMP_(ULONG) Release() override {
        long left = InterlockedDecrement(&refs_);
        if (!left)
            delete this;
        return left;
    }
    IFACEMETHODIMP Initialize(IStream *stream, DWORD) override {
        if (ready_)
            return HRESULT_FROM_WIN32(ERROR_ALREADY_INITIALIZED);
        if (!stream)
            return E_INVALIDARG;
        ready_ = true;
        if (!read_thumbnail(stream, png_))
            png_.clear();           // none: Explorer shows the icon
        return S_OK;
    }
    IFACEMETHODIMP GetThumbnail(UINT cx, HBITMAP *bitmap,
                                WTS_ALPHATYPE *alpha) override {
        if (!bitmap)
            return E_POINTER;
        *bitmap = nullptr;
        if (png_.empty())
            return E_FAIL;          // Explorer falls back to the icon
        *bitmap = png_bitmap(png_.data(), png_.size(), cx, nullptr, nullptr);
        if (alpha)
            *alpha = WTSAT_ARGB;
        return *bitmap ? S_OK : E_FAIL;
    }
};

// -------------------------------------------------------- preview handler

static const wchar_t PREVIEW_CLASS[] = L"InventCraftPreview";

class Preview : public IInitializeWithStream,
                public IPreviewHandler,
                public IObjectWithSite,
                public IOleWindow,
                public IPreviewHandlerVisuals {
    long refs_ = 1;
    std::vector<BYTE> png_;
    HWND parent_ = nullptr, window_ = nullptr;
    RECT rect_ = {};
    IUnknown *site_ = nullptr;
    HBITMAP picture_ = nullptr;
    UINT pw_ = 0, ph_ = 0;
    COLORREF background_ = RGB(255, 255, 255);

    static LRESULT CALLBACK proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
        Preview *self = (Preview *)GetWindowLongPtrW(hwnd, GWLP_USERDATA);
        if (msg == WM_NCCREATE) {
            self = (Preview *)((CREATESTRUCTW *)lp)->lpCreateParams;
            SetWindowLongPtrW(hwnd, GWLP_USERDATA, (LONG_PTR)self);
        }
        if (msg == WM_PAINT && self) {
            PAINTSTRUCT ps;
            HDC dc = BeginPaint(hwnd, &ps);
            self->paint(hwnd, dc);
            EndPaint(hwnd, &ps);
            return 0;
        }
        if (msg == WM_ERASEBKGND)
            return 1;
        return DefWindowProcW(hwnd, msg, wp, lp);
    }

    void paint(HWND hwnd, HDC dc) {
        RECT client;
        GetClientRect(hwnd, &client);
        HBRUSH brush = CreateSolidBrush(background_);
        FillRect(dc, &client, brush);
        DeleteObject(brush);
        if (!picture_)
            return;
        int cw = client.right - client.left, ch = client.bottom - client.top;
        // as large as fits, never blown up past twice its size
        double scale = std::min((double)cw / pw_, (double)ch / ph_);
        scale = std::min(scale, 2.0);
        int w = (int)(pw_ * scale), h = (int)(ph_ * scale);
        int x = (cw - w) / 2, y = (ch - h) / 2;
        HDC memory = CreateCompatibleDC(dc);
        HGDIOBJ old = SelectObject(memory, picture_);
        SetStretchBltMode(dc, HALFTONE);
        BLENDFUNCTION blend = {AC_SRC_OVER, 0, 255, AC_SRC_ALPHA};
        AlphaBlend(dc, x, y, w, h, memory, 0, 0, pw_, ph_, blend);
        SelectObject(memory, old);
        DeleteDC(memory);
    }

    HRESULT make_window() {
        if (!parent_)
            return E_FAIL;
        static bool registered = false;
        if (!registered) {
            WNDCLASSW wc = {};
            wc.lpfnWndProc = proc;
            wc.hInstance = g_module;
            wc.hCursor = LoadCursor(nullptr, IDC_ARROW);
            wc.lpszClassName = PREVIEW_CLASS;
            RegisterClassW(&wc);
            registered = true;
        }
        window_ = CreateWindowExW(
            0, PREVIEW_CLASS, L"", WS_CHILD | WS_VISIBLE | WS_CLIPSIBLINGS,
            rect_.left, rect_.top, rect_.right - rect_.left,
            rect_.bottom - rect_.top, parent_, nullptr, g_module, this);
        return window_ ? S_OK : HRESULT_FROM_WIN32(GetLastError());
    }

  public:
    Preview() { InterlockedIncrement(&g_objects); }
    virtual ~Preview() {
        if (picture_) DeleteObject(picture_);
        if (site_) site_->Release();
        InterlockedDecrement(&g_objects);
    }

    IFACEMETHODIMP QueryInterface(REFIID riid, void **ppv) override {
        static const QITAB table[] = {
            QITABENT(Preview, IInitializeWithStream),
            QITABENT(Preview, IPreviewHandler),
            QITABENT(Preview, IObjectWithSite),
            QITABENT(Preview, IOleWindow),
            QITABENT(Preview, IPreviewHandlerVisuals),
            {nullptr, 0}};
        return QISearch(this, table, riid, ppv);
    }
    IFACEMETHODIMP_(ULONG) AddRef() override {
        return InterlockedIncrement(&refs_);
    }
    IFACEMETHODIMP_(ULONG) Release() override {
        long left = InterlockedDecrement(&refs_);
        if (!left)
            delete this;
        return left;
    }

    IFACEMETHODIMP Initialize(IStream *stream, DWORD) override {
        if (!stream)
            return E_INVALIDARG;
        if (!read_thumbnail(stream, png_))
            png_.clear();
        return S_OK;
    }

    // IPreviewHandler
    IFACEMETHODIMP SetWindow(HWND hwnd, const RECT *rc) override {
        if (!hwnd || !rc)
            return E_INVALIDARG;
        parent_ = hwnd;
        rect_ = *rc;
        if (window_) {
            SetParent(window_, parent_);
            SetWindowPos(window_, nullptr, rect_.left, rect_.top,
                         rect_.right - rect_.left, rect_.bottom - rect_.top,
                         SWP_NOZORDER | SWP_NOACTIVATE);
        }
        return S_OK;
    }
    IFACEMETHODIMP SetRect(const RECT *rc) override {
        if (!rc)
            return E_INVALIDARG;
        rect_ = *rc;
        if (window_) {
            SetWindowPos(window_, nullptr, rect_.left, rect_.top,
                         rect_.right - rect_.left, rect_.bottom - rect_.top,
                         SWP_NOZORDER | SWP_NOACTIVATE);
            InvalidateRect(window_, nullptr, TRUE);
        }
        return S_OK;
    }
    IFACEMETHODIMP DoPreview() override {
        if (window_)
            return E_FAIL;
        if (!png_.empty())
            picture_ = png_bitmap(png_.data(), png_.size(), 0, &pw_, &ph_);
        png_.clear();
        png_.shrink_to_fit();
        if (!picture_)
            return E_FAIL;          // "no preview available"
        return make_window();
    }
    IFACEMETHODIMP Unload() override {
        if (window_) {
            DestroyWindow(window_);
            window_ = nullptr;
        }
        if (picture_) {
            DeleteObject(picture_);
            picture_ = nullptr;
        }
        png_.clear();
        return S_OK;
    }
    IFACEMETHODIMP SetFocus() override { return S_FALSE; }
    IFACEMETHODIMP QueryFocus(HWND *phwnd) override {
        if (!phwnd)
            return E_POINTER;
        *phwnd = GetFocus();
        return *phwnd ? S_OK : HRESULT_FROM_WIN32(GetLastError());
    }
    IFACEMETHODIMP TranslateAccelerator(MSG *msg) override {
        IPreviewHandlerFrame *frame = nullptr;
        HRESULT hr = S_FALSE;
        if (site_ && SUCCEEDED(site_->QueryInterface(IID_PPV_ARGS(&frame)))) {
            hr = frame->TranslateAccelerator(msg);
            frame->Release();
        }
        return hr;
    }

    // IObjectWithSite
    IFACEMETHODIMP SetSite(IUnknown *site) override {
        if (site_) {
            site_->Release();
            site_ = nullptr;
        }
        site_ = site;
        if (site_)
            site_->AddRef();
        return S_OK;
    }
    IFACEMETHODIMP GetSite(REFIID riid, void **ppv) override {
        if (!ppv)
            return E_POINTER;
        *ppv = nullptr;
        return site_ ? site_->QueryInterface(riid, ppv) : E_FAIL;
    }

    // IOleWindow
    IFACEMETHODIMP GetWindow(HWND *phwnd) override {
        if (!phwnd)
            return E_POINTER;
        *phwnd = parent_;
        return S_OK;
    }
    IFACEMETHODIMP ContextSensitiveHelp(BOOL) override { return E_NOTIMPL; }

    // IPreviewHandlerVisuals: the pane's own colour behind the picture
    IFACEMETHODIMP SetBackgroundColor(COLORREF colour) override {
        background_ = colour;
        if (window_) InvalidateRect(window_, nullptr, TRUE);
        return S_OK;
    }
    IFACEMETHODIMP SetFont(const LOGFONTW *) override { return S_OK; }
    IFACEMETHODIMP SetTextColor(COLORREF) override { return S_OK; }
};

// ---------------------------------------------------------- class factory

template <class T> class Factory : public IClassFactory {
    long refs_ = 1;

  public:
    IFACEMETHODIMP QueryInterface(REFIID riid, void **ppv) override {
        static const QITAB table[] = {QITABENT(Factory, IClassFactory),
                                      {nullptr, 0}};
        return QISearch(this, table, riid, ppv);
    }
    IFACEMETHODIMP_(ULONG) AddRef() override {
        return InterlockedIncrement(&refs_);
    }
    IFACEMETHODIMP_(ULONG) Release() override {
        long left = InterlockedDecrement(&refs_);
        if (!left)
            delete this;
        return left;
    }
    IFACEMETHODIMP CreateInstance(IUnknown *outer, REFIID riid,
                                  void **ppv) override {
        if (!ppv)
            return E_POINTER;
        *ppv = nullptr;
        if (outer)
            return CLASS_E_NOAGGREGATION;
        T *object = new (std::nothrow) T();
        if (!object)
            return E_OUTOFMEMORY;
        HRESULT hr = object->QueryInterface(riid, ppv);
        object->Release();
        return hr;
    }
    IFACEMETHODIMP LockServer(BOOL lock) override {
        if (lock)
            InterlockedIncrement(&g_locks);
        else
            InterlockedDecrement(&g_locks);
        return S_OK;
    }
};

// ------------------------------------------------------------- exports

BOOL APIENTRY DllMain(HINSTANCE module, DWORD reason, void *) {
    if (reason == DLL_PROCESS_ATTACH) {
        g_module = module;
        DisableThreadLibraryCalls(module);
    }
    return TRUE;
}

STDAPI DllGetClassObject(REFCLSID clsid, REFIID riid, void **ppv) {
    if (!ppv)
        return E_POINTER;
    *ppv = nullptr;
    IClassFactory *factory = nullptr;
    if (IsEqualCLSID(clsid, CLSID_Thumbnail))
        factory = new (std::nothrow) Factory<Thumbnail>();
    else if (IsEqualCLSID(clsid, CLSID_Preview))
        factory = new (std::nothrow) Factory<Preview>();
    else
        return CLASS_E_CLASSNOTAVAILABLE;
    if (!factory)
        return E_OUTOFMEMORY;
    HRESULT hr = factory->QueryInterface(riid, ppv);
    factory->Release();
    return hr;
}

STDAPI DllCanUnloadNow() {
    return (g_objects == 0 && g_locks == 0) ? S_OK : S_FALSE;
}
