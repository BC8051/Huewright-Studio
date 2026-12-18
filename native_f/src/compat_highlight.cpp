#include "tonerelay/compat_highlight.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>
#ifdef TR_WITH_CV
#include <opencv2/imgproc.hpp>
#endif
namespace tr {
bool studio_highlight_available() noexcept {
#ifdef TR_WITH_CV
    return true;
#else
    return false;
#endif
}
void set_studio_filter_threads(int threads){
    if(threads<1||threads>64)throw std::invalid_argument("invalid OpenCV thread count");
#ifdef TR_WITH_CV
    cv::setNumThreads(threads);
#endif
}
void studio_highlights(SceneFrame& frame,const SensorFrame& s,float amount,const std::function<bool()>& cancel){
#ifndef TR_WITH_CV
    (void)frame;(void)s;(void)amount;(void)cancel;
    throw std::runtime_error("Studio highlight mode needs OpenCV core and imgproc");
#else
    const int w=int(frame.width),h=int(frame.height),p=int(s.layout.period());
    if(w<=0||h<=0||frame.rgb.size()!=size_t(w)*h*3||frame.clipping.size()!=size_t(w)*h||
       !std::isfinite(amount)||amount<0||amount>1)
        throw std::invalid_argument("invalid compatible highlight input");
    frame.inferred_clipping.assign(size_t(w)*h,0);
    frame.highlight_flags.assign(size_t(w)*h,0);
    const auto any=std::any_of(frame.clipping.begin(),frame.clipping.end(),[](auto v){return v!=0;});
    if(!any)return;
    const size_t row=size_t(w)*3;
    constexpr int block=128,halo=56;
    cv::Mat kernel=cv::Mat::ones(1,p==2?3:7,CV_32F); if(p==2)kernel.at<float>(0,1)=2.f;
    std::vector<uint8_t> phase(p*p);
    for(int y=0;y<p;++y)for(int x=0;x<p;++x){
        int X=x,Y=y;if(s.flip&4)std::swap(X,Y);
        if(s.flip&1)X=(int(s.width)-1-X)%p;
        if(s.flip&2)Y=(int(s.height)-1-Y)%p;
        const auto c=s.layout.at((X+p)%p,(Y+p)%p);
        phase[y*p+x]=c==3?1:c;
    }
    std::vector<uint8_t> phase_rows(size_t(p)*w);
    for(int y=0;y<p;++y)for(int x=0;x<w;++x)phase_rows[size_t(y)*w+x]=phase[y*p+x%p];
    // Reuse two 3-float planes for the entire call. Inference needs only
    // two scalar inputs and outputs; all their views expire before the
    // same allocation becomes [weight, ratio, ratio^2] and its filter output.
    const int rows=std::min(h,block+2*halo);
    cv::Mat in_store(rows,w,CV_32FC3),out_store(rows,w,CV_32FC3);
    std::vector<uint8_t> inferred(size_t(rows)*w);
    // Keep the previous and next unedited halos, never a second RGB strip.
    // One preceding strip covers the entire halo, including for a short tail.
    static_assert(block>=halo);
    std::vector<float> previous,next;
    for(int first=0;first<h;first+=block){
        if(cancel&&cancel())throw std::runtime_error("cancelled");
        const int stop=std::min(first+block,h),lo=std::max(0,first-halo),hi=std::min(h,stop+halo);
        auto original=frame.clipping.data()+size_t(lo)*w;
        const auto count=size_t(hi-lo)*w;
        bool clipped=std::any_of(original,original+count,[](auto v){return v!=0;});
        if(!clipped){
            previous.clear(); // no writes: the next halo already lives in frame.rgb
            continue;
        }
        const size_t strip_first=size_t(first-lo)*w, strip_end=size_t(stop-lo)*w;
        const float* source=frame.rgb.data()+size_t(lo)*row;
        std::fill_n(inferred.begin(),count,uint8_t{0});
        {
            // Explicit standalone Mat headers keep OpenCV's border limited to
            // this exact strip. A parent ROI could read past the local halo.
            cv::Mat support(hi-lo,w,CV_32F,in_store.ptr<float>());
            cv::Mat hits(hi-lo,w,CV_32F,in_store.ptr<float>()+count);
            cv::Mat total(hi-lo,w,CV_32F,out_store.ptr<float>());
            cv::Mat weighted(hi-lo,w,CV_32F,out_store.ptr<float>()+count);
            for(unsigned ch=0;ch<3;++ch){
                const unsigned bit=1u<<ch;
                for(int y=lo;y<hi;++y){
                    auto* base=support.ptr<float>(y-lo);auto* values=hits.ptr<float>(y-lo);
                    const auto* classes=phase_rows.data()+size_t(y%p)*w;
                    for(int x=0;x<w;++x){base[x]=classes[x]==ch;values[x]=classes[x]==ch&&(original[size_t(y-lo)*w+x]&bit);}
                }
                cv::sepFilter2D(support,total,-1,kernel,kernel);
                cv::sepFilter2D(hits,weighted,-1,kernel,kernel);
                for(int y=lo;y<hi;++y){
                    const auto* dn=total.ptr<float>(y-lo);const auto* sum=weighted.ptr<float>(y-lo);
                    const auto* classes=phase_rows.data()+size_t(y%p)*w;
                    for(int x=0;x<w;++x){
                        const auto i=size_t(y-lo)*w+x;
                        if(classes[x]==ch?(original[i]&bit)!=0:sum[x]/std::max(dn[x],1e-6f)>=.70f)
                            inferred[i]|=uint8_t(bit);
                    }
                }
            }
        }
        std::copy(inferred.begin()+strip_first,inferred.begin()+strip_end,
                  frame.inferred_clipping.begin()+size_t(first)*w);
        // During recovery each output flag byte packs pending channels in
        // bits 0..2 and channels with a material gain in 3..5. Publish the
        // normal diagnostic values after the last guide has been tried.
        auto* flags=frame.highlight_flags.data()+size_t(lo)*w;
        bool partial_any=false;
        for(size_t i=strip_first;i<strip_end;++i){
            flags[i]=inferred[i]==7?0:inferred[i];
            partial_any|=flags[i]!=0;
        }
        next.clear();
        if(amount>0&&partial_any){
            if(stop<h)next.assign(frame.rgb.begin()+size_t(stop-halo)*row,
                                  frame.rgb.begin()+size_t(stop)*row);
            cv::Mat input(hi-lo,w,CV_32FC3,in_store.data),filtered(hi-lo,w,CV_32FC3,out_store.data);
            auto* moments=input.ptr<cv::Vec3f>();
            for(unsigned ch=0;ch<3;++ch){
                const unsigned bit=1u<<ch;
                for(unsigned guide:{1u,0u,2u}){
                    if(guide==ch)continue;
                    const unsigned gb=1u<<guide;
                    bool required=false;
                    for(size_t i=strip_first;i<strip_end;++i)
                        if((flags[i]&bit)&&!(inferred[i]&gb)){required=true;break;}
                    if(!required)continue;
                    bool valid_any=false;
                    // Writes in this strip can only touch inferred channels.
                    // Those channels are excluded from every subsequent moment
                    // and guide. The preceding halo is read from its snapshot
                    // because masks at the edge of another strip may differ.
                    auto collect=[&](size_t start,size_t end,const float* base){
                        for(size_t i=start;i<end;++i){
                            const float c=base[3*i+ch],g=base[3*i+guide];
                            const bool valid=!(inferred[i]&(bit|gb))&&g>.04f&&c>.025f;
                            if(valid){
                                const float r=std::clamp(c/std::max(g,.02f),.24f,4.f);
                                moments[i]={1.f,r,r*r};valid_any=true;
                            }else moments[i]={0.f,0.f,0.f};
                        }
                    };
                    if(!previous.empty())collect(0,strip_first,previous.data());
                    collect(previous.empty()?0:strip_first,count,source);
                    if(!valid_any)continue;
                    cv::GaussianBlur(input,filtered,cv::Size{},8.);
                    auto apply=[&](bool distant){
                        const auto* stats=filtered.ptr<cv::Vec3f>();
                        bool remains=false;
                        for(size_t i=strip_first;i<strip_end;++i){
                            if(!(flags[i]&bit)||(inferred[i]&gb))continue;
                            const auto [weight,sum,squares]=std::array<float,3>{
                                 stats[i][0],stats[i][1],stats[i][2]};
                            const float divisor=std::max(weight,1e-5f),mean=sum/divisor, spread=squares/divisor-mean*mean;
                            const float sigma=(distant?.13f:.22f)*mean;
                            const bool accepted=distant?(weight>=.09f&&spread<sigma*sigma)
                                                       :(weight>=.055f&&spread<=sigma*sigma);
                            if(accepted){
                                const auto out=size_t(lo)*w+i;
                                const float delta=std::clamp(mean*source[3*i+guide]-source[3*i+ch],0.f,distant?.65f:.85f);
                                frame.rgb[3*out+ch]+=delta*(distant?.72f*amount:amount);
                                flags[i]&=uint8_t(~bit); // a channel is written at most once
                                if(delta>1e-4f)flags[i]|=uint8_t(bit<<3);
                            }else remains=true;
                        }
                        return remains;
                    };
                    if(apply(false)){
                        cv::boxFilter(input,filtered,-1,cv::Size(97,97));
                        apply(true);
                    }
                }
            }
        }
        previous.swap(next);
        for(size_t i=strip_first;i<strip_end;++i){
            const auto mask=inferred[i];
            const auto recovered=flags[i]>>3;
            const bool partial=mask>0&&mask<7,full=mask==7;
            const bool unreliable=full||(partial&&(mask&uint8_t(~recovered))!=0);
            flags[i]=uint8_t(partial|(full?2:0)|(recovered?4:0)|(unreliable?8:0));
        }
    }
#endif
}
}
