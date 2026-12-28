#pragma once
#include <juce_cryptography/juce_cryptography.h>
#include <juce_gui_basics/juce_gui_basics.h>
#include <cmath>
#include <vector>

namespace qqscore {
// Each tile is an independently verifiable representation of the original frames.
// Only tiles intersecting the visible range need to be decoded during navigation.
class NativePitchLayer {
    enum class Encoding { png, floats, deflatedFloats };
    struct Tile {
        int first, columns;
        juce::var data;
        Encoding encoding;
        juce::String digest;
        juce::Image bitmap;
        unsigned long long age=0;
    };
    std::vector<Tile> tiles;
    juce::Array<juce::File> roots;
    double frame=0, firstCenter=0;
    int columns=0, overviewGroup=0;
    juce::Image overview;
    unsigned long long clock=0;

    static bool allowedName(const juce::String& name) {
        if (!name.startsWith("Pitch-") || !name.endsWith(".qqpitch")) return false;
        const auto stem=name.substring(6,name.length()-8);
        const auto index=stem.fromFirstOccurrenceOf("-",false,false);
        return stem.length()>25 && stem[24]=='-' && stem.substring(0,24).containsOnly("0123456789abcdef")
            && index.isNotEmpty() && index.containsOnly("0123456789");
    }
    static juce::Image alphaImage(const char* bytes,int n,bool floats){
        juce::Image mask(juce::Image::SingleChannel,n,88,true);
        juce::Image::BitmapData pixels(mask,juce::Image::BitmapData::writeOnly);
        for(int row=0;row<88;++row){
            auto* dest=pixels.getLinePointer(87-row);
            if(!floats){std::memcpy(dest,bytes+(size_t)row*n,n);continue;}
            for(int c=0;c<n;++c){
                const auto word=juce::ByteOrder::littleEndianInt(bytes+((size_t)row*n+c)*4);
                float value;std::memcpy(&value,&word,4);
                value=value>0?std::min(1.f,value):0.f;
                dest[c]=(juce::uint8)std::nearbyint((value*value)*255.f);
            }
        }
        return mask;
    }
    juce::Image decode(const Tile& t) const {
        using namespace juce;
        constexpr int maxBytes=512*1024;
        MemoryOutputStream data;
        const auto encoded=t.data["base64"].toString();
        if (encoded.isNotEmpty()) {
            if(encoded.length()>4*(maxBytes/3+2)||!Base64::convertFromBase64(data,encoded))return {};
        } else {
            const auto name=t.data["file"].toString();
            const int64 offset=t.data["offset"], length=t.data["length"];
            if(!allowedName(name)||offset<8||length<=0||length>maxBytes)return {};
            bool got=false;
            for(const auto& dir:roots){
                auto input=dir.getChildFile(name).createInputStream();
                if(!input||offset>input->getTotalLength()-length)continue;
                char header[8];
                if(input->read(header,8)!=8||std::memcmp(header,"QQPITCH1",8)!=0||!input->setPosition(offset))continue;
                if(data.writeFromInputStream(*input,length)!=length)return {};
                got=true;break;
            }
            if(!got)return {};
        }
        auto* bytes=static_cast<const char*>(data.getData());
        const int floatBytes=t.columns*88*4;
        if(t.encoding==Encoding::deflatedFloats){
            MemoryInputStream input(bytes,data.getDataSize(),false);
            GZIPDecompressorInputStream decoder(input);
            MemoryBlock inflated;
            if(decoder.readIntoMemoryBlock(inflated,floatBytes+1)!=(size_t)floatBytes ||
               SHA256(inflated.getData(),inflated.getSize()).toHexString()!=t.digest)return {};
            return alphaImage(static_cast<const char*>(inflated.getData()),t.columns,true);
        }
        if(SHA256(bytes,data.getDataSize()).toHexString()!=t.digest)return {};
        if(t.encoding==Encoding::floats)return data.getDataSize()==(size_t)floatBytes?alphaImage(bytes,t.columns,true):Image();
        if(data.getDataSize()<24||data.getDataSize()>maxBytes||std::memcmp(bytes,"\x89PNG\r\n\x1a\n",8)!=0
           ||ByteOrder::bigEndianInt(bytes+16)!=(uint32)t.columns||ByteOrder::bigEndianInt(bytes+20)!=88
           )return {};
        return ImageFileFormat::loadFrom(bytes,data.getDataSize());
    }
public:
    void configure(const juce::var& score) {
        using namespace juce;
        tiles.clear();roots.clear();clock=0;columns=0;frame=0;overview={};overviewGroup=0;
        const auto source=score["pitch_native"];
        const bool prism=source["format"].toString()=="prism-f32le-tiles-1";
        if((!prism && source["format"].toString()!="qq-f32le-tiles-1") || (int)source["rows"]!=88)return;
        // Earlier Prism captures retained these two matrices without their axes or PNG tiles.
        const auto profile=source["profile"].toString();
        const bool legacy=prism && source["dtype"].toString()=="<f4" &&
            (profile=="ac piano" || profile=="guitar dist") &&
            !source.hasProperty("first_midi") && !source.hasProperty("frame_seconds");
        if(!legacy && (!source.hasProperty("first_midi") || (int)source["first_midi"]!=21))return;
        firstCenter=source.getProperty("first_center_seconds",0.);if(!std::isfinite(firstCenter))return;
        frame=legacy?.024:double(source["frame_seconds"]);columns=source["columns"];auto* array=source["tiles"].getArray();
        if(!std::isfinite(frame)||frame<=0||columns<1||!array||array->size()>100000)return;
        const auto scorePath=score["file"].toString(), fallback=source["directory"].toString();
        if(File::isAbsolutePath(scorePath))roots.add(File(scorePath).getParentDirectory());
        if(File::isAbsolutePath(fallback))roots.addIfNotAlreadyThere(File(fallback));
        int expected=0;
        for(const auto& item:*array){
            int n=item["columns"];
            auto desc=item["image"];auto encoding=Encoding::png;
            if(!desc.isObject()){desc=item["float_data_raw"];encoding=Encoding::floats;}
            if(!desc.isObject() && prism){desc=item["float_data"];encoding=Encoding::deflatedFloats;}
            if((int)item["first"]!=expected||n<=0||n>1024||expected>columns-n||!desc.isObject()){
                tiles.clear();return;
            }
            tiles.push_back({expected,n,desc,encoding,(encoding==Encoding::png?desc:item)["sha256"].toString(),{}});expected+=n;
        }
        if(expected!=columns){tiles.clear();return;}
        const auto mask=source["overview_alpha"];const int count=mask["columns"],group=mask["group"];
        if(group>0&&count>0&&count<=2048&&1+(columns-1)/group==count){
            const auto encoded=mask["base64"].toString();MemoryOutputStream data;
            if(encoded.length()<=4*(88*count/3+2)&&Base64::convertFromBase64(data,encoded)
               &&data.getDataSize()==(size_t)88*count&&SHA256(data.getData(),data.getDataSize()).toHexString()==mask["sha256"].toString()){
                overview=alphaImage((const char*)data.getData(),count,false);overviewGroup=group;
            }
        }
    }
    bool available() const {return !tiles.empty();}
    bool draw(juce::Graphics& g,juce::Colour colour,double start,double span,float left,float width,float y,float rowHeight,bool hasOverview){
        using namespace juce;
        if(!available()||span<=0)return false;
        // A frame is centred on its timestamp. Overview projection is appropriate
        // only when the screen cannot resolve individual source frames.
        const auto first=std::max(0.,std::floor((start-firstCenter)/frame+.5)),end=std::ceil((start+span-firstCenter)/frame+.5);
        auto it=std::lower_bound(tiles.begin(),tiles.end(),first,[](const Tile& t,double at){return t.first+t.columns<=at;});
        g.setColour(colour);g.setImageResamplingQuality(Graphics::lowResamplingQuality);
        auto paintOverview=[&]{
            if(overview.isNull())return false;
            const float x=left+(float)((firstCenter-.5*frame-start)*width/span);
            g.drawImageTransformed(overview,AffineTransform::scale((float)(frame*overviewGroup*width/span),rowHeight).translated(x,y),true);
            return true;
        };
        if((hasOverview||!overview.isNull())&&span/frame>16.*1024.&&span/frame>4.*width)return paintOverview();
        for(;it!=tiles.end()&&it->first<end;++it){
            if(it->bitmap.isNull()){
                if(it->age==0)it->bitmap=decode(*it);
                if(it->bitmap.isNull()){it->age=++clock;return paintOverview();}
            }
        }
        it=std::lower_bound(tiles.begin(),tiles.end(),first,[](const Tile& t,double at){return t.first+t.columns<=at;});
        for(;it!=tiles.end()&&it->first<end;++it){
            it->age=++clock;
            const float x=left+(float)((firstCenter+(it->first-.5)*frame-start)*width/span);
            g.drawImageTransformed(it->bitmap,AffineTransform::scale((float)(frame*width/span),rowHeight).translated(x,y),true);
        }
        // Retain the recent view plus either neighbour when scrolling.
        const auto window=(unsigned long long)std::max(8.,std::ceil(span/frame/1024.)+4.);
        if(clock>window)for(auto& t:tiles)if(t.age&&t.age<clock-window){t.bitmap={};t.age=0;}
        return true;
    }
};
}
