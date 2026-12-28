#pragma once

// Test-only, local to the HWND hierarchy that this process owns. The real
// editor is asked to paint to a memory DIB. No screen or desktop DC is read.
inline void observeOwnView(HWND parent,const fs::path& dir) {
    HWND child=GetWindow(parent,GW_CHILD);
    if(!child) return;
    DWORD pid{};GetWindowThreadProcessId(child,&pid);if(pid!=GetCurrentProcessId())return;
    RECT bounds{};if(!GetClientRect(child,&bounds))return;
    const int width=bounds.right-bounds.left,height=bounds.bottom-bounds.top;
    if(width<1 || height<1 || width>8192 || height>8192) return;
    HDC dc=CreateCompatibleDC(nullptr);
    if(!dc)return;
    const auto endDC=onExit([&]{DeleteDC(dc);});
    BITMAPINFO info{};info.bmiHeader.biSize=sizeof(BITMAPINFOHEADER);info.bmiHeader.biWidth=width;
    info.bmiHeader.biHeight=-height;info.bmiHeader.biPlanes=1;info.bmiHeader.biBitCount=32;info.bmiHeader.biCompression=BI_RGB;
    void* pixels{};
    HBITMAP bitmap=CreateDIBSection(dc,&info,DIB_RGB_COLORS,&pixels,nullptr,0);
    if(!bitmap || !pixels)return;
    const auto cleanBitmap=onExit([&]{DeleteObject(bitmap);});
    HGDIOBJ old=SelectObject(dc,bitmap);
    const auto deselect=onExit([&]{SelectObject(dc,old);});
    const size_t bytes=size_t(width)*height*4;
    std::memset(pixels,0x31,bytes);
    SendMessageW(child,WM_PRINTCLIENT,reinterpret_cast<WPARAM>(dc),PRF_CLIENT|PRF_CHILDREN|PRF_ERASEBKGND);
    GdiFlush();
    BITMAPFILEHEADER fh{};fh.bfType=0x4d42;
    fh.bfOffBits=sizeof(BITMAPFILEHEADER)+sizeof(BITMAPINFOHEADER);fh.bfSize=static_cast<DWORD>(fh.bfOffBits+bytes);
    std::ofstream output(dir/"view-printclient.bmp",std::ios::binary);
    output.write(reinterpret_cast<const char*>(&fh),sizeof(fh));
    output.write(reinterpret_cast<const char*>(&info.bmiHeader),sizeof(info.bmiHeader));
    output.write(reinterpret_cast<const char*>(pixels),bytes);
    wchar_t name[256]{};GetClassNameW(child,name,256);
    std::cerr<<"Own WM_PRINTCLIENT class="<<fs::path(name).u8string()<<" size="<<width<<"x"<<height<<"\n";
}
