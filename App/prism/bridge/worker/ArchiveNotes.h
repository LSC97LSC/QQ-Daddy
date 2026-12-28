#pragma once

namespace bridge {
using Bytes = ArchiveAccess::Bytes;

class Cursor {
    const Bytes& b;
public:
    size_t pos{};
    explicit Cursor(const Bytes& raw): b(raw) {}
    size_t reserve(size_t n) {
        require(pos<=b.size() && n<=b.size()-pos,"Truncated v4 document.");
        const size_t previous=pos; pos+=n; return previous;
    }
    template<class T> T read() {
        T v{}; const auto at=reserve(sizeof v); std::memcpy(&v,b.data()+at,sizeof v); return v;
    }
    std::string text() {
        const auto* begin=reinterpret_cast<const char*>(b.data()+pos);
        const auto* end=static_cast<const char*>(std::memchr(begin,0,b.size()-pos));
        require(end,"Unterminated v4 document field.");
        const size_t length=static_cast<size_t>(end-begin);
        reserve(length+1); return {begin,length};
    }
};

struct Event {
    float start{},end{};
    unsigned pitch{};
    float volume{},score{};
};

struct Notes {
    size_t flag{},flagEnd{},matrix{},start{},end{};
    std::string flagText,mod,source,name,region,sequence,groupXml;
    int32_t columns{};
    double projectStart{},projectEnd{},sourceStart{},sourceEnd{};
    std::vector<Event> current;
    explicit Notes(const Bytes& b) {
        Cursor r(b);
        require(r.read<int32_t>()==4,"Expected Prism v4.");
        const auto xml=r.text();
        const std::string field="NotesEdited=\"";
        const size_t p=xml.find(field), group=xml.find("<PitchGroup ");
        require(group!=std::string::npos && xml.find("<PitchGroup ",group+1)==std::string::npos &&
                p!=std::string::npos && p>group && xml.find(field,p+1)==std::string::npos,
                "Expected one marked Prism track group.");
        const auto groupEnd=xml.find('>',group);
        require(groupEnd!=std::string::npos,"Incomplete pitch group.");
        groupXml=xml.substr(group,groupEnd-group);
        const size_t v=p+field.size();
        const auto close=xml.find('"',v); require(close!=std::string::npos,"Invalid NotesEdited attribute.");
        flagText=xml.substr(v,close-v);
        require(flagText=="0" || flagText=="1" || flagText=="0.0" || flagText=="1.0","Unknown NotesEdited value.");
        flag=4+v; flagEnd=4+close;
        require(r.read<int64_t>()==1,"Worker requires its own single-modification document.");
        mod=r.text(); source=r.text();
        require(r.read<int32_t>()==1,"Worker requires its own single-region document.");
        name=r.text(); region=r.text(); sequence=r.text();
        require(r.read<int32_t>()==1 && r.text()=="note","Expected one analyzed PITCH matrix.");
        const int32_t rows=r.read<int32_t>(),cols=r.read<int32_t>();
        require(rows==88 && cols>0,"Unsupported Prism PITCH dimensions.");
        columns=cols;matrix=r.pos;
        r.reserve(size_t(rows)*size_t(cols)*sizeof(float));
        start=r.pos;
        const int64_t n=r.read<int64_t>();
        require(n>=0 && uint64_t(n)<=(b.size()-r.pos)/17,"Invalid current note count.");
        current.reserve(static_cast<size_t>(n));
        for (int64_t i=0;i<n;++i) {
            Event e;
            e.start=r.read<float>(); e.end=r.read<float>(); e.pitch=r.read<uint8_t>();
            e.volume=r.read<float>(); e.score=r.read<float>();
            require(std::isfinite(e.start) && std::isfinite(e.end) && e.end>e.start && e.pitch<=127 &&
                    ((std::isfinite(e.volume) && e.volume>=0 && e.volume<=1 && std::isfinite(e.score)) ||
                     (std::isnan(e.volume) && std::isnan(e.score))),
                    "Invalid current note data.");
            current.push_back(e);
        }
        end=r.pos;
        const int64_t other=r.read<int64_t>();
        require(other>=0 && uint64_t(other)<=(b.size()-r.pos)/17,"Invalid alternate note list.");
        r.reserve(static_cast<size_t>(other)*17);
        r.read<float>(); projectStart=r.read<double>(); projectEnd=r.read<double>();
        sourceStart=r.read<double>(); sourceEnd=r.read<double>();
        r.read<float>(); r.read<int32_t>(); r.read<int32_t>();
        require(r.pos==b.size(),"Unexpected trailing bytes in Prism v4 document.");
    }
};

inline Bytes copyNotes(const Bytes& fresh,const Notes& dest,const Bytes& edited,const Notes& src) {
    require(dest.mod==src.mod && dest.source==src.source && dest.region==src.region &&
            dest.sequence==src.sequence && dest.projectStart==src.projectStart && dest.projectEnd==src.projectEnd &&
            dest.sourceStart==src.sourceStart && dest.sourceEnd==src.sourceEnd,"Archive region binding mismatch.");
    Bytes result;
    result.reserve(fresh.size()-(dest.end-dest.start)+(src.end-src.start));
    result.insert(result.end(),fresh.begin(),fresh.begin()+dest.flag);
    result.insert(result.end(),edited.begin()+src.flag,edited.begin()+src.flagEnd);
    result.insert(result.end(),fresh.begin()+dest.flagEnd,fresh.begin()+dest.start);
    result.insert(result.end(),edited.begin()+src.start,edited.begin()+src.end);
    result.insert(result.end(),fresh.begin()+dest.end,fresh.end());
    return result;
}

// Retain the new host's object identities and analysis metadata. Transplant only
// the measured PITCH matrix, edit flag and current notes after PCM verification.
inline Bytes portableEdit(const Bytes& fresh, const Notes& dest, const Bytes& edited, const Notes& src) {
    require(dest.start-dest.matrix == src.start-src.matrix &&
            std::abs(dest.sourceStart-src.sourceStart)<0.00001 &&
            std::abs(dest.sourceEnd-src.sourceEnd)<0.00001, "Embedded review region or matrix bounds differ.");
    Bytes result;
    result.insert(result.end(),fresh.begin(),fresh.begin()+dest.flag);
    result.insert(result.end(),edited.begin()+src.flag,edited.begin()+src.flagEnd);
    result.insert(result.end(),fresh.begin()+dest.flagEnd,fresh.begin()+dest.matrix);
    result.insert(result.end(),edited.begin()+src.matrix,edited.begin()+src.end);
    result.insert(result.end(),fresh.begin()+dest.end,fresh.end());
    return result;
}

inline bool sameNotes(const Bytes& a,const Notes& first,const Bytes& b,const Notes& second) {
    return std::equal(a.begin()+first.start,a.begin()+first.end,b.begin()+second.start,b.begin()+second.end);
}
} // namespace bridge
