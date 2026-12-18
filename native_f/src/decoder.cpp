#include "tonerelay/decoder.hpp"
#include <libraw/libraw.h>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstring>
#include <memory>
#include <stdexcept>

namespace tr {
namespace {
struct Decoder : LibRaw { using LibRaw::adjust_bl; };
using Clock=std::chrono::steady_clock;
double seconds(Clock::time_point a){return std::chrono::duration<double>(Clock::now()-a).count();}
void checked(int code,const char* stage){
    if(code)throw std::runtime_error(std::string(stage)+": "+LibRaw::strerror(code));
}
}
SensorFrame decode(const std::filesystem::path& path, DecodeStages* stages,EmbeddedPreview* preview){
    // Keep the large decoder off the process stack, including on Windows.
    auto storage=std::make_unique<Decoder>();
    auto& raw=*storage;
    raw.imgdata.rawparams.max_raw_memory_mb=768;
    auto time=Clock::now();
    checked(raw.open_file(path.c_str()),"open");
    if(stages)stages->open=seconds(time);
    const auto& md=raw.imgdata.idata;
    const auto& size=raw.imgdata.sizes;
    if((md.filters!=9&&md.filters<=1000)||md.is_foveon||md.colors!=3||
       !std::isfinite(size.pixel_aspect)||std::abs(size.pixel_aspect-1)>.002||
       !size.raw_width||!size.raw_height||size.raw_width>20000||size.raw_height>20000||
       size.raw_height>120000000u/size.raw_width)
        throw std::runtime_error("unsupported sensor layout, geometry or aspect");
    time=Clock::now();
    checked(raw.unpack(),"unpack");
    if(stages)stages->unpack=seconds(time);
    time=Clock::now();
    if(!raw.imgdata.rawdata.raw_image)throw std::runtime_error("no single-sample UINT16 mosaic");
    SensorFrame out;
    out.width=size.width;out.height=size.height;out.raw_width=size.raw_width;out.raw_height=size.raw_height;
    out.left=size.left_margin;out.top=size.top_margin;out.stride=out.width;out.flip=size.flip;
    out.layout.type=md.filters==9?Cfa::xtrans:Cfa::bayer;
    const auto& orig=raw.imgdata.rawdata.color;
    // LibRaw's metadata-only black adjustment folds supported repeat blocks into
    // channel levels. No black subtraction, scaling or postprocess touches DN.
    const auto bh=orig.cblack[4],bw=orig.cblack[5];
    if(bh && bw && (bh>64||bw>64||bh*bw>LIBRAW_CBLACK_SIZE-6))
        throw std::runtime_error("unsupported black calibration dimensions");
    raw.imgdata.color=orig;
    raw.adjust_bl();
    const auto& cal=raw.imgdata.color;
    if(cal.cblack[4]&&cal.cblack[5]) throw std::runtime_error("spatial black calibration not yet supported");
    for(unsigned i=0;i<4;++i){
        out.black[i]=float(cal.cblack[i]);out.wb[i]=orig.cam_mul[i];
        out.white[i]=orig.linear_max[i]>out.black[i]+8?float(orig.linear_max[i]):float(orig.maximum);
    }
    auto p=out.layout.period();
    for(unsigned y=0;y<p;++y)for(unsigned x=0;x<p;++x) {
        int ch=raw.COLOR(y,x);
        if(ch<0||ch>3)throw std::runtime_error("invalid LibRaw CFA channel");
        out.layout.phase[y*p+x]=uint8_t(ch);
    }
    for(int c=0;c<3;++c){
        const char* colors="RGB";
        auto index=std::find(md.cdesc,md.cdesc+4,colors[c])-md.cdesc;
        if(index>=4)throw std::runtime_error("CFA channel labels missing");
        for(int j=0;j<3;++j)out.xyz_to_camera[c][j]=orig.cam_xyz[index][j];
    }
    const size_t pitch=size.raw_pitch?size.raw_pitch:size.raw_width*sizeof(uint16_t);
    if(!out.width||!out.height||out.left+out.width>out.raw_width||out.top+out.height>out.raw_height||
       pitch%sizeof(uint16_t)||pitch/sizeof(uint16_t)<out.raw_width||pitch/sizeof(uint16_t)>40000)
        throw std::runtime_error("invalid LibRaw active bounds or raw row pitch");
    out.dn.resize(out.width*out.height);
    for(size_t y=0;y<out.height;++y){
        auto line=raw.imgdata.rawdata.raw_image+(out.top+y)*(pitch/sizeof(uint16_t))+out.left;
        std::copy_n(line,out.width,out.dn.data()+y*out.stride);
    }
    out.make=md.make;out.model=md.model;out.container=path.extension().string();
    out.decoder=LibRaw::version();out.unpacker=raw.unpack_function_name();out.bit_depth=orig.raw_bps;
    out.iso=raw.imgdata.other.iso_speed;out.shutter=raw.imgdata.other.shutter;out.aperture=raw.imgdata.other.aperture;
    out.validate();
    if(stages)stages->copy=seconds(time);
    if(preview){
        time=Clock::now();
        *preview={};
        if(raw.unpack_thumb()==LIBRAW_SUCCESS){
            int err=0;
            std::unique_ptr<libraw_processed_image_t,decltype(&LibRaw::dcraw_clear_mem)> thumb(
                raw.dcraw_make_mem_thumb(&err),LibRaw::dcraw_clear_mem);
            if(thumb&&err==0){
                if(thumb->type==LIBRAW_IMAGE_JPEG) *preview=studio_jpeg_preview(
                    std::span<const unsigned char>(thumb->data,thumb->data_size));
                else if(thumb->type==LIBRAW_IMAGE_BITMAP&&thumb->colors==3&&thumb->bits==8&&
                        size_t(thumb->width)*thumb->height>=19200&&
                        size_t(thumb->width)*thumb->height*3==thumb->data_size&&thumb->data_size<=64u*1024*1024)
                    *preview={thumb->width,thumb->height,
                              std::vector<uint8_t>(thumb->data,thumb->data+thumb->data_size)};
            }
        }
        if(stages)stages->preview=seconds(time);
    }
    return out;
}
}
