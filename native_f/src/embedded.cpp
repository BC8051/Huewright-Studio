#include "tonerelay/embedded.hpp"
#include <algorithm>
#include <cmath>
#include <csetjmp>
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <jpeglib.h>
#include <lcms2.h>
#include <memory>
namespace tr {
namespace {
struct Jpeg {
    jpeg_decompress_struct info{};
    jpeg_error_mgr error{};
    std::jmp_buf abort;
    uint8_t* data{};
    unsigned char* icc{};
    bool ready=false;
    ~Jpeg(){if(ready)jpeg_destroy_decompress(&info);std::free(data);std::free(icc);}
};
void failed(j_common_ptr src){std::longjmp(static_cast<Jpeg*>(src->client_data)->abort,1);}
void quiet(j_common_ptr){}
std::pair<int,int> interval(int i,int n,int m){
    const double scale=double(n)/m,center=(i+.5)*scale, radius=.5*std::max(1.,scale);
    const auto l=std::max(0,int(center-radius+.5)),r=std::min(n,int(center+radius+.5));
    int a=l,b=r;
    while(a<b&&(a-center+.5)/scale<=-.5)++a;
    while(a<b&&(b-.5-center)/scale>.5)--b;
    if(a>=b){a=std::clamp(int(center),0,n-1);b=a+1;}
    return {a,b};
}
int round_aspect(int other,double aspect,bool scale_width){
    const double ideal=scale_width?other*aspect:other/aspect;
    const int a=std::max(1,int(std::floor(ideal))),b=std::max(1,int(std::ceil(ideal)));
    const double diffA=std::abs(aspect-(scale_width?double(a)/other:double(other)/a));
    const double diffB=std::abs(aspect-(scale_width?double(b)/other:double(other)/b));
    return diffA<=diffB?a:b;
}
std::vector<uint8_t> box_thumbnail(const uint8_t* source,int w,int h,int width,int height){
    std::vector<uint8_t> horizontal(size_t(width)*h*3), out(size_t(width)*height*3);
    for(int x=0;x<width;++x){
        auto [a,b]=interval(x,w,width);const int n=b-a;
        for(int y=0;y<h;++y)for(int c=0;c<3;++c){
            int sum=0;for(int i=a;i<b;++i)sum+=source[3*(size_t(y)*w+i)+c];
            horizontal[3*(size_t(y)*width+x)+c]=uint8_t((sum+n/2)/n);
        }
    }
    for(int y=0;y<height;++y){
        auto [a,b]=interval(y,h,height);const int n=b-a;
        for(int x=0;x<width*3;++x){
            int sum=0;for(int i=a;i<b;++i)sum+=horizontal[size_t(i)*width*3+x];
            out[size_t(y)*width*3+x]=uint8_t((sum+n/2)/n);
        }
    }
    return out;
}
}
EmbeddedPreview studio_jpeg_preview(std::span<const unsigned char> source){
    if(source.empty()||source.size()>64u*1024*1024)return {};
    auto state=std::make_unique<Jpeg>();
    auto& s=*state;
    s.info.err=jpeg_std_error(&s.error);
    s.error.error_exit=failed;s.error.output_message=quiet;s.info.client_data=&s;
    if(setjmp(s.abort))return {};
    s.ready=true;jpeg_create_decompress(&s.info);
    jpeg_mem_src(&s.info,source.data(),static_cast<unsigned long>(source.size()));
    jpeg_save_markers(&s.info,JPEG_APP0+2,0xffff);
    jpeg_read_header(&s.info,TRUE);
    const auto w=s.info.image_width,h=s.info.image_height;
    if(!w||!h||w>20000||h>20000||h>90000000u/w||w*h<19200||
       (s.info.num_components!=1&&s.info.num_components!=3))return {};
    s.info.out_color_space=JCS_RGB;
    const unsigned limit=std::min(w/416,h/416);
    s.info.scale_num=1;s.info.scale_denom=limit>=8?8:limit>=4?4:limit>=2?2:1;
    unsigned int icc_size=0;
    jpeg_read_icc_profile(&s.info,&s.icc,&icc_size);
    jpeg_start_decompress(&s.info);
    const auto dw=s.info.output_width,dh=s.info.output_height;
    s.data=static_cast<uint8_t*>(std::malloc(size_t(dw)*dh*3));
    if(!s.data)return {};
    while(s.info.output_scanline<dh){
        auto* p=s.data+size_t(s.info.output_scanline)*dw*3;
        if(jpeg_read_scanlines(&s.info,&p,1)!=1)return {};
    }
    jpeg_finish_decompress(&s.info);
    int tw=int(dw),th=int(dh);
    if(dw>832||dh>832){
        const double aspect=double(dw)/dh;
        if(aspect>=1){tw=832;th=round_aspect(tw,aspect,false);}
        else {th=832;tw=round_aspect(th,aspect,true);}
    }
    auto pixels=(tw==int(dw)&&th==int(dh))?std::vector<uint8_t>(s.data,s.data+size_t(dw)*dh*3)
                                         :box_thumbnail(s.data,dw,dh,tw,th);
    if(s.icc&&icc_size){
        std::unique_ptr<void,decltype(&cmsCloseProfile)> src(cmsOpenProfileFromMem(s.icc,icc_size),cmsCloseProfile);
        std::unique_ptr<void,decltype(&cmsCloseProfile)> dst(cmsCreate_sRGBProfile(),cmsCloseProfile);
        if(!src||!dst)return {};
        std::unique_ptr<void,decltype(&cmsDeleteTransform)> convert(
            cmsCreateTransform(src.get(),TYPE_RGB_8,dst.get(),TYPE_RGB_8,INTENT_PERCEPTUAL,0),cmsDeleteTransform);
        if(!convert)return {};
        cmsDoTransform(convert.get(),pixels.data(),pixels.data(),cmsUInt32Number(tw*th));
    }
    return {size_t(tw),size_t(th),std::move(pixels)};
}
}
