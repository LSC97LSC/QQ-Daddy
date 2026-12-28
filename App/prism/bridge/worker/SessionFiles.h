#pragma once
#include <bcrypt.h>
#include <array>
#include <set>

namespace bridge {
struct Handle {
    HANDLE h{};
    ~Handle() { reset(); }
    void reset() {
        if (h && h!=INVALID_HANDLE_VALUE) CloseHandle(h);
        h=nullptr;
    }
    explicit operator bool() const { return h && h!=INVALID_HANDLE_VALUE; }
    Handle()=default;
    Handle(const Handle&)=delete;
    Handle& operator=(const Handle&)=delete;
};

class SHA256 {
    BCRYPT_ALG_HANDLE alg{};
    BCRYPT_HASH_HANDLE hash{};
public:
    SHA256() {
        require(BCryptOpenAlgorithmProvider(&alg,BCRYPT_SHA256_ALGORITHM,nullptr,0)>=0,"SHA256 provider unavailable.");
        if (BCryptCreateHash(alg,&hash,nullptr,0,nullptr,0,0)<0) {
            BCryptCloseAlgorithmProvider(alg,0); throw std::runtime_error("SHA256 creation failed.");
        }
    }
    ~SHA256(){ BCryptDestroyHash(hash); BCryptCloseAlgorithmProvider(alg,0); }
    void append(const void* p,size_t n) {
        auto* pos=static_cast<const uint8_t*>(p);
        while(n) {
            const auto len=static_cast<ULONG>(std::min<size_t>(n,1u<<20));
            require(BCryptHashData(hash,const_cast<PUCHAR>(pos),len,0)>=0,"SHA256 update failed.");
            pos+=len; n-=len;
        }
    }
    std::string finish() {
        std::array<uint8_t,32> d{};
        require(BCryptFinishHash(hash,d.data(),32,0)>=0,"SHA256 completion failed.");
        std::ostringstream out; out<<std::hex<<std::setfill('0');
        for (auto v:d) out<<std::setw(2)<<int(v);
        return out.str();
    }
};
inline std::string sha(const void* p,size_t n){SHA256 s;s.append(p,n);return s.finish();}
inline std::string digest(const Bytes& b){return sha(b.data(),b.size());}
inline std::string fileDigest(HANDLE file) {
    SHA256 s; std::array<uint8_t,65536> data{};
    for (;;) {
        DWORD got{};
        require(ReadFile(file,data.data(),static_cast<DWORD>(data.size()),&got,nullptr),"WAV hash read failed.");
        if (!got) return s.finish();
        s.append(data.data(),got);
    }
}
inline Bytes readFile(const fs::path& file,size_t max=SIZE_MAX) {
    std::ifstream input(file,std::ios::binary);
    input.exceptions(std::ios::badbit|std::ios::failbit);
    const auto size=fs::file_size(file);
    require(size<=max,"Request file exceeds the supported size.");
    Bytes b(static_cast<size_t>(size));
    if (!b.empty()) input.read(reinterpret_cast<char*>(b.data()),static_cast<std::streamsize>(b.size()));
    return b;
}
inline std::string textFile(const fs::path& f,size_t max=65536) {
    const auto b=readFile(f,max); return {b.begin(),b.end()};
}
inline fs::path extendedPath(const fs::path& path) {
    if (path.empty()) return {};
    const auto value=fs::absolute(path).lexically_normal().wstring();
    if (value.rfind(L"\\\\?\\",0)==0) return path;
    if (value.rfind(L"\\\\",0)==0) return fs::path(L"\\\\?\\UNC\\"+value.substr(2));
    return fs::path(L"\\\\?\\"+value);
}
inline void atomicFile(const fs::path& path,const void* p,size_t n) {
    static unsigned long long counter{};
    const auto temp=path.parent_path()/(L".tmp-"+std::to_wstring(GetCurrentProcessId())+L"-"+std::to_wstring(++counter));
    Handle out;
    out.h=CreateFileW(temp.c_str(),GENERIC_WRITE,0,nullptr,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,nullptr);
    require(bool(out),"Temporary output could not be created.");
    const auto* bytes=static_cast<const uint8_t*>(p);
    while(n) {
        const DWORD chunk=static_cast<DWORD>(std::min<size_t>(1u<<20,n));
        DWORD done{};
        require(WriteFile(out.h,bytes,chunk,&done,nullptr) && done==chunk,"Output write failed.");
        n-=chunk; bytes+=chunk;
    }
    require(FlushFileBuffers(out.h),"Output flush failed."); out.reset();
    require(MoveFileExW(temp.c_str(),path.c_str(),MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH),"Atomic output commit failed.");
}
inline void atomicText(const fs::path& path,const std::string& value){atomicFile(path,value.data(),value.size());}
inline bool validId(const std::string& id) {
    if (id.empty() || id.size()>64) return false;
    for(char c:id) if (!(c>='a'&&c<='z') && !(c>='A'&&c<='Z') && !(c>='0'&&c<='9') && c!='_' && c!='-') return false;
    std::string upper=id;
    for(auto& c:upper) if(c>='a'&&c<='z') c=char(c-'a'+'A');
    return upper!="CON" && upper!="NUL" && upper!="PRN" && upper!="AUX" &&
           !(upper.size()==4 && (upper.compare(0,3,"COM")==0 || upper.compare(0,3,"LPT")==0) && upper.back()>='0' && upper.back()<='9');
}
} // namespace bridge
