#pragma once
// Publish the result of a licensed analysis. The score receives only numerical
// frames, group preferences and note data. All coordinates refer to the original WAV.
namespace bridge {
inline std::string pitchBase64(const uint8_t* p,size_t n){
    static constexpr char abc[]="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    std::string out;out.reserve(4*((n+2)/3));
    for(size_t i=0;i<n;i+=3){
        const unsigned v=(unsigned(p[i])<<16)|(i+1<n?unsigned(p[i+1])<<8:0u)|(i+2<n?p[i+2]:0u);
        out.push_back(abc[v>>18]);out.push_back(abc[(v>>12)&63]);
        out.push_back(i+1<n?abc[(v>>6)&63]:'=');out.push_back(i+2<n?abc[v&63]:'=');
    }
    return out;
}
inline std::string pitchAttribute(const std::string& group,const std::string& name,const char* fallback){
    const auto field=" "+name+"=\"";const auto at=group.find(field);
    if(at==std::string::npos)return fallback;
    const auto start=at+field.size(),end=group.find('"',start);
    return end==std::string::npos?fallback:group.substr(start,end-start);
}
inline uint8_t pitchAlpha(float value){
    if(!(value>0.f))return 0;
    const float x=std::min(1.f,value);
    return static_cast<uint8_t>(std::nearbyint((x*x)*255.f));
}
inline std::string writePitchResult(const fs::path& dir,const Bytes& data,const Notes& src,const std::string& previous){
    constexpr size_t rows=88,tileLimit=1024,inlineSize=4*1024*1024,partLimit=16*1024*1024;
    const auto size=src.start-src.matrix,cols=static_cast<size_t>(src.columns);
    require(size==rows*cols*4,"Mismatched PITCH extent.");
    const auto* pcm=data.data()+src.matrix;
    const auto signature=sha(pcm,size);
    const auto profile=pitchAttribute(src.groupXml,"Profile","general");
    const auto groupSignature=signature+src.groupXml;
    if(groupSignature==previous)return previous;
    const auto boolean=[&](const char* key,bool defaultValue){
        return pitchAttribute(src.groupXml,key,defaultValue?"1":"0")=="1"?"true":"false";};
    const auto numeric=[&](const char* key,const char* fallback){
        try {const double v=std::stod(pitchAttribute(src.groupXml,key,fallback));
             if(std::isfinite(v)&&v>=0.&&v<=2.){std::ostringstream s;s<<std::setprecision(17)<<v;return s.str();}}
        catch(const std::exception&){}return std::string(fallback);};
    const bool display=profile=="general", sidecar=size>inlineSize;
    std::ostringstream out;
    out<<"{\"prism_unplayable_notes\":[";
    bool firstException=true;
    for(size_t i=0;i<src.current.size();++i)if(std::isnan(src.current[i].volume)){
        if(!firstException)out<<",";firstException=false;
        out<<"{\"index\":"<<i<<",\"record_le_hex\":\"";
        const auto record=src.start+8+17*i;
        for(size_t j=0;j<17;++j)out<<std::hex<<std::setfill('0')<<std::setw(2)<<unsigned(data[record+j]);
        out<<std::dec<<"\"}";
    }
    out<<"],\"prism_defaults\":{\"profile\":"<<jsonString(profile)<<",\"note_start\":"<<numeric("NoteStart","0.6")
       <<",\"pitch\":"<<boolean("ShowNotes",false)<<",\"midi\":"<<boolean("ShowMidi",true)
       <<",\"listen_audio\":"<<boolean("PlayAudio",true)<<",\"listen_midi\":"<<boolean("PlayMidi",false)
       <<",\"audio_gain\":"<<numeric("AudioPlayVol","1")<<",\"midi_gain\":"<<numeric("MidiVol","1")<<"},"
       <<"\"pitch_native\":{\"format\":\"prism-f32le-tiles-1\",\"dtype\":\"<f4\",\"rows\":88,\"columns\":"<<cols
       <<",\"order\":\"ascending-row,ascending-frame\",\"sha256\":"<<jsonString(signature)<<",\"profile\":"<<jsonString(profile);
    if(display)out<<",\"first_midi\":21,\"frame_seconds\":0.024,\"first_center_seconds\":0";
    if(sidecar)out<<",\"external\":true";
    out<<",\"tiles\":[";
    size_t partIndex=0;Bytes part;
    auto name=[&]{return "Pitch-"+signature.substr(0,24)+"-"+std::to_string(partIndex)+".qqpitch";};
    auto flush=[&]{if(!part.empty()){atomicFile(dir/name(),part.data(),part.size());part.clear();++partIndex;}};
    const size_t grouping=std::max<size_t>(1,(cols+2047)/2048),overviewColumns=(cols+grouping-1)/grouping;
    Bytes overview(sidecar&&display?rows*overviewColumns:0);
    for(size_t frame=0;frame<cols;frame+=tileLimit){
        const auto n=std::min(tileLimit,cols-frame);
        Bytes tile(rows*n*4);
        for(size_t row=0;row<rows;++row){
            const auto* input=pcm+(row*cols+frame)*4;
            std::memcpy(tile.data()+row*n*4,input,n*4);
            if(!overview.empty())for(size_t c=0;c<n;++c){
                float v;std::memcpy(&v,input+c*4,4);
                auto& alpha=overview[row*overviewColumns+(frame+c)/grouping];
                alpha=std::max(alpha,pitchAlpha(v));
            }
        }
        if(frame)out<<",";
        out<<"{\"first\":"<<frame<<",\"columns\":"<<n<<",\"sha256\":"<<jsonString(digest(tile))<<",\"float_data_raw\":{";
        if(sidecar){
            if(part.size()+tile.size()>partLimit)flush();
            if(part.empty()){constexpr char tag[]="QQPITCH1";part.insert(part.end(),tag,tag+8);}
            out<<"\"file\":"<<jsonString(name())<<",\"offset\":"<<part.size()<<",\"length\":"<<tile.size();
            part.insert(part.end(),tile.begin(),tile.end());
        }else out<<"\"base64\":"<<jsonString(pitchBase64(tile.data(),tile.size()));
        out<<"}}";
    }
    flush();out<<"]";
    if(!overview.empty())out<<",\"overview_alpha\":{\"columns\":"<<overviewColumns<<",\"group\":"<<grouping
        <<",\"sha256\":"<<jsonString(digest(overview))<<",\"base64\":"<<jsonString(pitchBase64(overview.data(),overview.size()))<<"}";
    out<<"}}\n";
    atomicText(dir/"pitch-native.json",out.str());
    return groupSignature;
}
} // namespace bridge
