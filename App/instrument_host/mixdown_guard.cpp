// Fingerprint a single, caller-owned Cubase 14 export dialog. No image leaves
// this one-shot helper. No background service, input simulation or disk cache.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Security.Cryptography.h>
#include <winrt/Windows.Security.Cryptography.Core.h>
#include <winrt/Windows.Storage.Streams.h>
#include <string>
#include <cstdio>
#include <vector>
#include <algorithm>

using namespace winrt;
namespace Crypto = winrt::Windows::Security::Cryptography;

static bool matches(HWND w,DWORD pid) {
    DWORD actual=0;
    wchar_t title[128]{}, klass[128]{};
    if(!w || !pid || GetForegroundWindow()!=w || !IsWindowVisible(w) ||
       IsIconic(w) || !IsWindowEnabled(w) || !GetWindowThreadProcessId(w,&actual) ||
       pid!=actual || !GetWindowTextW(w,title,128) || !GetClassNameW(w,klass,128)) return false;
    return !wcsncmp(klass,L"SteinbergWindowClass",wcslen(L"SteinbergWindowClass")) && (!wcscmp(title,L"导出音频缩混")
           || !wcscmp(title,L"Export Audio Mixdown") || !wcscmp(title,L"音频缩混"));
}

int wmain(int argc,wchar_t** argv) try {
    if (argc!=3) return 2;
    DWORD pid=wcstoul(argv[1],nullptr,10);
    HWND hwnd=reinterpret_cast<HWND>(_wcstoui64(argv[2],nullptr,10));
    if (!matches(hwnd,pid))return 3;
    handle process{OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION,FALSE,pid)};
    wchar_t exe[4096]{}; DWORD chars=4096;
    if(!process || !QueryFullProcessImageNameW(process.get(),0,exe,&chars) ||
       !wcsrchr(exe,L'\\') || _wcsicmp(wcsrchr(exe,L'\\'),L"\\Cubase14.exe"))return 4;
    init_apartment(apartment_type::multi_threaded);
    SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    RECT rect{};
    if(!GetWindowRect(hwnd,&rect))return 5;
    int width=rect.right-rect.left,height=rect.bottom-rect.top;
    if(width<480||height<380||width>4100||height>2700||width*height>6500000)return 6;
    if(!matches(hwnd,pid))return 7;
    HDC dc=CreateCompatibleDC(nullptr);
    if(!dc)return 8;
    BITMAPINFO bi{};
    auto& hdr=bi.bmiHeader;
    hdr.biSize=sizeof(hdr);hdr.biWidth=width;hdr.biHeight=-height;
    hdr.biPlanes=1;hdr.biBitCount=32;hdr.biCompression=BI_RGB;
    void* bits=nullptr;
    HBITMAP target=CreateDIBSection(dc,&bi,DIB_RGB_COLORS,&bits,nullptr,0);
    if(!target||!bits){DeleteDC(dc);return 8;}
    auto old=SelectObject(dc,target);
    std::vector<uint8_t> data(size_t(width)*height*4);
    const bool ok=old && PrintWindow(hwnd,dc,PW_RENDERFULLCONTENT) && GdiFlush();
    if(ok)memcpy(data.data(),bits,data.size());
    if(old)SelectObject(dc,old);
    DeleteObject(target);
    DeleteDC(dc);
    if(!ok)return 9;
    if(!matches(hwnd,pid))return 10;
    bool levels[256]{};
    for(size_t i=1;i<data.size();i+=4)levels[data[i]]=true;
    if(std::count(std::begin(levels),std::end(levels),true)<32)return 11;
    using CB=Crypto::CryptographicBuffer;
    auto algo=Crypto::Core::HashAlgorithmProvider::OpenAlgorithm(L"SHA256");
    auto hash=[&](int x,int y,int w,int h) {
        if(x<0||y<0||x+w>width||y+h>height)return std::string("-");
        auto digest=algo.CreateHash();
        std::vector<uint8_t> region(size_t(w)*h*4);
        for(int i=0;i<h;++i)memcpy(region.data()+i*w*4,data.data()+((i+y)*width+x)*4,w*4);
        digest.Append(CB::CreateFromByteArray(region));
        return to_string(CB::EncodeToHexString(digest.GetValueAndReset()));
    };
    // Exact anchors for the tested Mandarin 14.0.41 layout. No OCR or
    // coordinate clicks. Unknown configurations always fail closed.
    RECT client{}; POINT origin{};
    if(!GetClientRect(hwnd,&client)||!ClientToScreen(hwnd,&origin))return 14;
    const int cx=origin.x-rect.left,cy=origin.y-rect.top;
    // Exclude non-client shadows and the alpha channel (GDI leaves it undefined).
    // Keep the full preview, path, settings, channel list and buttons.
    auto saved=data;
    for(size_t i=3;i<data.size();i+=4)data[i]=0;
    if (width==985 && height==856) {
        // A caret can blink only inside the transient name control. The caller
        // verifies its exact value via WM_GETTEXT before and after printing.
        // Preserve the preview directly below even in this state.
        HWND edit=FindWindowExW(hwnd,nullptr,L"Edit",nullptr);
        HWND focus=nullptr;
        GUITHREADINFO gi{};gi.cbSize=sizeof(gi);
        if(GetGUIThreadInfo(GetWindowThreadProcessId(hwnd,nullptr),&gi))focus=gi.hwndFocus;
        if (!edit && focus && IsChild(hwnd,focus)) {
            wchar_t label[24]{};
            if(GetClassNameW(focus,label,24)&&!wcscmp(label,L"Edit"))edit=focus;
        }
        RECT er{};
        if(edit && GetWindowRect(edit,&er) && er.top>=rect.top+90 && er.bottom<=rect.top+126
           && er.left>=rect.left+488 && er.right<=rect.left+898) {
            for(int y=er.top-rect.top;y<er.bottom-rect.top;++y)
                memset(data.data()+(y*width+er.left-rect.left)*4,0,(er.right-er.left)*4);
        }
    }
    const auto full=hash(cx,cy,client.right,client.bottom);
    data.swap(saved);
    printf("%d %d %s %s %s %s %s %s %s %s %s\n",width,height,full.c_str(),
        hash(30,height-142,88,19).c_str(),hash(width-172,height-56,129,20).c_str(),
        hash(34,93,159,103).c_str(),hash(34,503,275,30).c_str(),
        hash(356,251,563,149).c_str(),hash(358,468,274,63).c_str(),
        hash(472,height-118,95,24).c_str(),hash(485,184,190,22).c_str());
    return 0;
} catch (winrt::hresult_error const& error) {
    fwprintf(stderr,L"capture error %08x %s\n",unsigned(error.code().value),error.message().c_str());
    return 12;
} catch (...) {return 13;}
