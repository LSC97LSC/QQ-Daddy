#include "ScoreSpectrum.h"
#include <cmath>
namespace qqscore {
using namespace juce;
constexpr int perNote=3, imageRows=128*perNote;

void ScoreSpectrum::request(const String& path,double start,double duration,int pixels) {
    int width=jlimit(96,1536,((pixels+31)/32)*32);
    {ScopedLock guard(lock);
        if(wanted.path==path&&wanted.start==start&&wanted.duration==duration&&wanted.width==width)return;
        if(wanted.path!=path)ready={};
        wanted={path,start,duration,width,{}};++serial;
    }
    if(path.isNotEmpty()&&!isThreadRunning())startThread(Thread::Priority::low);
    notify();
}
void ScoreSpectrum::run(){
    unsigned finished=0;
    while(!threadShouldExit()){
        unsigned sequence;Tile tile;
        {ScopedLock guard(lock);sequence=serial.load();tile=wanted;}
        if(sequence==finished){wait(-1);continue;}
        if(tile.path.isNotEmpty()&&tile.duration>0){
            bool needPreview;
            {ScopedLock guard(lock);needPreview=ready.image.isNull()||ready.start>tile.start||ready.start+ready.duration<tile.start+tile.duration;}
            if(needPreview&&tile.width>160){
                auto fast=tile;fast.width=128;fast.image=render(fast,sequence);
                if(!fast.image.isNull()){ScopedLock guard(lock);if(sequence==serial.load()){ready=std::move(fast);changed=true;}}
            }
            if(sequence==serial.load())tile.image=render(tile,sequence);
        }
        finished=sequence;
        {ScopedLock guard(lock);if(sequence==serial.load()){ready=std::move(tile);changed=true;}}
    }
}
Image ScoreSpectrum::render(const Tile& tile,unsigned sequence){
    if(!File::isAbsolutePath(tile.path))return {};
    WavAudioFormat wav;
    auto stream=File(tile.path).createInputStream();
    if(!stream)return {};
    std::unique_ptr<AudioFormatReader> reader(wav.createReaderFor(stream.release(),true));
    if(!reader||reader->numChannels<1)return {};
    Image img(Image::ARGB,tile.width,imageRows,true);
    Image::BitmapData data(img,Image::BitmapData::writeOnly);
    auto sr=reader->sampleRate;
    // Long windows separate bass fundamentals, short windows follow treble transients.
    for(int band=0;band<3;++band){
        int order=jlimit(8,16,roundToInt(std::log2(sr*(band==0?.36:band==1?.095:.028))));
        int n=1<<order,channels=jmin(2,(int)reader->numChannels);
        dsp::FFT fft(order);
        std::vector<float> window(n),scratch(2*n),magnitudes(n/2+1);
        for(int i=0;i<n;++i)window[i]=.5f-.5f*std::cos(MathConstants<float>::twoPi*i/n);
        AudioBuffer<float> input(channels,n);
        for(int x=0;x<tile.width;++x){
            if(threadShouldExit()||sequence!=serial.load())return {};
            auto pos=std::llround((tile.start+(x+.5)*tile.duration/tile.width)*sr)-n/2;
            if(!reader->read(&input,0,n,pos,true,true))return {};
            std::fill(magnitudes.begin(),magnitudes.end(),0.f);
            for(int ch=0;ch<channels;++ch){
                FloatVectorOperations::multiply(scratch.data(),input.getReadPointer(ch),window.data(),n);
                fft.performFrequencyOnlyForwardTransform(scratch.data(),true);
                for(int k=0;k<=n/2;++k)magnitudes[k]=jmax(magnitudes[k],scratch[k]);
            }
            for(int y=0;y<imageRows;++y){
                double midi=127.5-(y+.5)/perNote;
                if((midi<53?0:midi<77?1:2)!=band)continue;
                auto bin=440.*std::exp2((midi-69.)/12)*n/sr;
                int k=(int)bin;if(k>=n/2)continue;
                double amp=(magnitudes[k]+(bin-k)*(magnitudes[k+1]-magnitudes[k]))*4/n;
                auto level=jlimit(0.f,1.f,(float)((Decibels::gainToDecibels(amp,-80.)+74.)/74.));
                if(level>.035f)data.setPixelColour(x,y,Colour(0xff4abce6).interpolatedWith(Colour(0xffe9c680),level*level).withAlpha(.84f*level));
            }
        }
    }
    return img;
}
void ScoreSpectrum::paint(Graphics& g,Rectangle<int> roll,double start,double duration,int low,int high){
    Tile tile;{ScopedLock guard(lock);tile=ready;}
    if(tile.image.isNull()||duration<=0||roll.isEmpty())return;
    const float row=(float)roll.getHeight()/(high-low+1);
    auto transform=AffineTransform::scale((float)(roll.getWidth()*tile.duration/duration/tile.width),row/perNote)
        .translated((float)(roll.getX()+(tile.start-start)*roll.getWidth()/duration),roll.getY()+(high-127)*row);
    Graphics::ScopedSaveState clip(g);g.reduceClipRegion(roll);g.drawImageTransformed(tile.image,transform);
}
}
