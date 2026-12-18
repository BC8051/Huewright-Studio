#include "tonerelay/raw.hpp"
#include "tonerelay/compat_highlight.hpp"
#include <algorithm>
#include <atomic>
#include <thread>
#include <mutex>
#include <exception>
#include <chrono>
#include <cmath>
#include <stdexcept>

namespace tr {
namespace {
using Clock=std::chrono::steady_clock;
double seconds(Clock::time_point a) {return std::chrono::duration<double>(Clock::now()-a).count();}
unsigned rgb(unsigned c){return c==3?1:c;}
int reflect(int x,int n){
    if(n==1)return 0;
    while(x<0||x>=n) x=x<0?-x:2*n-2-x;
    return x;
}
}
unsigned Layout::period() const {return type==Cfa::bayer?2:6;}
unsigned Layout::at(size_t x,size_t y) const {auto p=period(); return phase[(y%p)*p+x%p];}
void Layout::validate() const {
    if(type!=Cfa::bayer&&type!=Cfa::xtrans) throw std::invalid_argument("unsupported CFA");
    std::array<unsigned,3> counts{};
    auto p=period();
    for(unsigned i=0;i<p*p;++i) {
        if(phase[i]>3)throw std::invalid_argument("invalid CFA channel");
        counts[rgb(phase[i])]++;
    }
    if(type==Cfa::bayer){
        if(counts!=std::array<unsigned,3>{1,2,1}||((rgb(phase[0])==1)!=(rgb(phase[3])==1)))
            throw std::invalid_argument("invalid Bayer pattern");
    }else{
        constexpr const char* canonical="GGRGGBGGBGGRBRGRBGGGBGGRGGRGGBRBGBRG";
        constexpr const char* names="RGB";
        bool match=false;
        for(int t=0;t<8&&!match;++t)for(int oy=0;oy<6&&!match;++oy)for(int ox=0;ox<6&&!match;++ox){
            match=true;
            for(int y=0;y<6;++y)for(int x=0;x<6;++x){
                int a=(x+ox)%6,b=(y+oy)%6;
                if(t&1)std::swap(a,b);
                if(t&2)a=5-a;
                if(t&4)b=5-b;
                if(canonical[6*b+a]!=names[rgb(phase[y*6+x])])match=false;
            }
        }
        if(!match) throw std::invalid_argument("unsupported X-Trans geometry");
    }
}
void SensorFrame::validate() const{
    if(!width||!height||width>20000||height>20000||stride<width||height>120000000/stride||
       dn.size()!=height*stride) throw std::invalid_argument("invalid sensor dimensions or backing buffer");
    if(left>raw_width||top>raw_height||width>raw_width-left||height>raw_height-top)
        throw std::invalid_argument("invalid active rect");
    if(flip<0||flip>7)throw std::invalid_argument("unsupported orientation");
    layout.validate();
    const auto p=layout.period();
    for(unsigned i=0;i<p*p;++i){
        auto ch=layout.phase[i]; auto span=white[ch]-black[ch];
        if(!std::isfinite(span)||span<16||black[ch]<0||white[ch]>65536)
            throw std::invalid_argument("invalid black/white calibration");
    }
}
Matrix working_matrix(Matrix source){
    constexpr Matrix xyz{{{.4124564,.3575761,.1804375},{.2126729,.7151522,.0721750},{.0193339,.1191920,.9503041}}};
    double a[3][6]{};
    Matrix forward{};
    for(int i=0;i<3;++i){
        double sum=0;
        for(int j=0;j<3;++j){
            for(int k=0;k<3;++k) a[i][j]+=source[i][k]*xyz[k][j];
            sum+=a[i][j];
        }
        if(!std::isfinite(sum)||sum<=1e-5)throw std::invalid_argument("invalid camera matrix");
        for(int j=0;j<3;++j)forward[i][j]=(a[i][j]/=sum);
        a[i][i+3]=1;
    }
    for(int i=0;i<3;++i){
        int k=i;
        for(int r=i+1;r<3;++r)if(std::abs(a[r][i])>std::abs(a[k][i]))k=r;
        if(std::abs(a[k][i])<1e-9)throw std::invalid_argument("singular camera matrix");
        for(int j=0;j<6;++j)std::swap(a[k][j],a[i][j]);
        const auto d=a[i][i]; for(double& v:a[i])v/=d;
        for(int r=0;r<3;++r)if(r!=i){const auto f=a[r][i];for(int j=0;j<6;++j)a[r][j]-=f*a[i][j];}
    }
    Matrix out{};
    double direct=0,inverse=0;
    for(int i=0;i<3;++i) {
        double row=0,inv=0;
        for(int j=0;j<3;++j) {out[i][j]=a[i][j+3];row+=std::abs(forward[i][j]);inv+=std::abs(out[i][j]);}
        direct=std::max(row,direct); inverse=std::max(inv,inverse);
    }
    if(!std::isfinite(direct*inverse)||direct*inverse>40)throw std::invalid_argument("ill-conditioned matrix");
    return out;
}
static SceneFrame develop_impl(const SensorFrame& s,SensorFrame* owned,bool edge,Stages* stages,const std::function<bool()>& cancelled,float recovery,HighlightMode highlight_mode,StageTrace* trace,CpuOptions cpu){
    s.validate();
    if(!std::isfinite(recovery)||recovery<0||recovery>1)throw std::invalid_argument("invalid highlight recovery");
    if(cpu.workers<1||cpu.workers>8||cpu.strip_rows<16||cpu.strip_rows>512)
        throw std::invalid_argument("workers must be 1–8 and strip rows 16–512");
    const auto matrix=working_matrix(s.xyz_to_camera);
    auto check=[&]{if(cancelled&&cancelled())throw std::runtime_error("cancelled");};
    check();
    const int w=static_cast<int>(s.width),h=static_cast<int>(s.height), p=static_cast<int>(s.layout.period());
    SceneFrame out;
    out.width=(s.flip&4)?s.height:s.width;out.height=(s.flip&4)?s.width:s.height;
    out.rgb.resize(s.width*s.height*3);
    out.clipping.resize(s.width*s.height);
    if(trace){
        if(!trace->width||!trace->height||trace->width>512||trace->height>512||
           trace->x>out.width||trace->width>out.width-trace->x||
           trace->y>out.height||trace->height>out.height-trace->y)
            throw std::invalid_argument("trace ROI must be in image and <=512x512");
        trace->normalized_wb.resize(size_t(trace->width)*trace->height);
        trace->demosaiced.resize(trace->normalized_wb.size()*3);
        trace->post_highlight.resize(trace->demosaiced.size());
    }
    float scale=0;
    for(int i=0;i<p*p;++i) {auto c=s.layout.phase[i];scale=std::max(scale,s.white[c]-s.black[c]);}
    const float g0=std::isfinite(s.wb[1])&&s.wb[1]>0?s.wb[1]:1;
    std::array<float,4> factor{};
    for(int c=0;c<4;++c) factor[c]=std::clamp(std::isfinite(s.wb[c])&&s.wb[c]>0?s.wb[c]/g0:1.f,.125f,8.f)/scale;
    // Cache CFA classes for one vertical period. Avoid a dynamic x modulo
    // and repeated CFA channel mapping inside each convolution tap.
    std::vector<uint8_t> row_classes(size_t(p)*w);
    for(int y=0;y<p;++y)for(int x=0;x<w;++x)
        row_classes[size_t(y)*w+x]=uint8_t(rgb(s.layout.at(x,y)));
    const int radius=p==2?1:4;
    int opposing[6][6][2][2]{};
    if(p==6) for(int y=0;y<p;++y)for(int x=0;x<p;++x)if(rgb(s.layout.at(x,y))!=1)
        for(int axis=0;axis<2;++axis)for(int d=0;d<2;++d)for(int i=1;i<p;++i){
            int step=d?i:-i;
            int xx=(x+(axis?step:0)+p)%p, yy=(y+(axis?0:step)+p)%p;
            if(rgb(s.layout.at(xx,yy))==1){opposing[y][x][axis][d]=i;break;}
        }
    std::array<float,9> k{};
    for(int i=-radius;i<=radius;++i)k[i+radius]=p==2?(i==0?2.f:1.f):std::exp(-float(i*i)/(2*2.1f*2.1f));
    // Warm support weights depend only on the CFA row phase and boundary reflection,
    // never on sensor values. The reference path still computes them on each tap.
    std::vector<float> horizontal_support;
    if(p==6&&!cpu.reference_horizontal){
        horizontal_support.resize(size_t(p)*3*w);
        for(int y=0;y<p;++y)for(unsigned ch=0;ch<3;++ch)for(int x=0;x<w;++x){
            float weight=0;
            for(int dx=-radius;dx<=radius;++dx)
                if(row_classes[size_t(y)*w+reflect(x+dx,w)]==ch)weight+=k[dx+radius];
            horizontal_support[(size_t(y)*3+ch)*w+x]=weight;
        }
    }
    // Only the two physical edges break periodic support. An interior row
    // has exactly one of six denominators; edge rows use their reflected Y.
    const size_t support_rows=size_t(p)+2*radius;
    auto support_slot=[&](int y){
        if(y<radius)return size_t(p+y);
        if(y>=h-radius)return size_t(p+radius+y-(h-radius));
        return size_t(y%p);
    };
    std::vector<float> vertical_support;
    if(!horizontal_support.empty()){
        vertical_support.resize(support_rows*3*w);
        std::vector<bool> computed(support_rows,false);
        for(int y=0;y<h;++y){
            const auto slot=support_slot(y);
            if(computed[slot])continue;
            computed[slot]=true;
            for(unsigned ch=0;ch<3;++ch)for(int x=0;x<w;++x){
                float weight=0;
                for(int dy=-radius;dy<=radius;++dy){
                    const int yy=reflect(y+dy,h);
                    weight+=k[dy+radius]*horizontal_support[(size_t(yy%p)*3+ch)*w+x];
                }
                vertical_support[(slot*3+ch)*w+x]=weight;
            }
        }
    }
    struct Scratch {
        std::vector<float> norm,green,numer,weights,masked;
        std::array<std::vector<float>,2> energy,support;
        double normalize{},interpolate{};
    };
    const int strip_rows=int(cpu.strip_rows);
    const int strips=(h+strip_rows-1)/strip_rows;
    // Use a nominal element-payload estimate (including horizontal products
    // and energy) to constrain concurrency. Allocator capacity and RSS differ.
    const size_t scratch_per_worker=size_t(std::min(h,strip_rows+20))*w*(p==6?9:2)*sizeof(float);
    const size_t memory_limit=256u*1024u*1024u;
    const unsigned worker_count=unsigned(std::min({size_t(cpu.workers),size_t(strips),
                                            std::max(size_t(1),memory_limit/std::max(size_t(1),scratch_per_worker))}));
    auto process_strip=[&](int first,Scratch& scratch){
        const int stop=std::min(h,first+strip_rows),lo=std::max(0,first-2*radius-2),hi=std::min(h,stop+2*radius+2);
        auto time=Clock::now();
        auto& norm=scratch.norm;auto& green=scratch.green;
        norm.resize(size_t(hi-lo)*w);green.resize(norm.size());
        auto index=[&](int x,int y){return size_t(y-lo)*w+x;};
        auto sample=[&](int x,int y){return norm[index(reflect(x,w),reflect(y,h))];};
        auto color=[&](int x,int y){return row_classes[size_t(y%p)*w+x];};
        for(int y=lo;y<hi;++y)for(int x=0;x<w;++x){
            auto c=s.layout.at(x,y);
            norm[index(x,y)]=std::max(0.f,float(s.dn[size_t(y)*s.stride+x])-s.black[c])*factor[c];
        }
        if(stages)scratch.normalize+=seconds(time);
        time=Clock::now();
        auto interpolate=[&](int x,int y,unsigned ch,bool difference){
            float sum=0,weight=0;
            for(int dy=-radius;dy<=radius;++dy){
                int yy=reflect(y+dy,h);
                float sx=0,wx=0;
                for(int dx=-radius;dx<=radius;++dx){
                    int xx=reflect(x+dx,w);
                    if(color(xx,yy)!=ch)continue;
                    auto ix=index(xx,yy);
                    auto v=norm[ix]-(difference?green[ix]:0.f);
                    sx+=k[dx+radius]*v;wx+=k[dx+radius];
                }
                sum+=k[dy+radius]*sx;weight+=k[dy+radius]*wx;
            }
            return sum/std::max(weight,1e-6f);
        };
        // X-Trans uses separable numerator and support filters. Store only
        // horizontal products for the current strip, never an extra full RGB frame.
        auto& numer=scratch.numer;auto& weights=scratch.weights;
        int filter_lo=0;
        auto prepare=[&](unsigned channel,bool differences,int start,int end){
            filter_lo=start;
            if(p!=6)return;
            numer.resize(size_t(end-start)*w);
            if(cpu.reference_horizontal)weights.resize(numer.size());
            else scratch.masked.resize(size_t(w)+2*radius);
            for(int y=start;y<end;++y){
                const auto* classes=row_classes.data()+size_t(y%p)*w;
                auto* dest=numer.data()+size_t(y-start)*w;
                const auto base=index(0,y);
                if(!cpu.reference_horizontal){
                    // Pad once then use contiguous taps. Unmeasured lanes are zero,
                    // retaining the original scalar accumulation order (no fast math).
                    auto* in=scratch.masked.data()+radius;
                    for(int x=0;x<w;++x)
                        in[x]=classes[x]==channel?(norm[base+x]-(differences?green[base+x]:0.f)):0.f;
                    for(int dx=1;dx<=radius;++dx){in[-dx]=in[reflect(-dx,w)];in[w-1+dx]=in[reflect(w-1+dx,w)];}
                    for(int x=0;x<w;++x){
                        float sum=0;
                        for(int dx=-4;dx<=4;++dx)sum+=k[dx+4]*in[x+dx];
                        dest[x]=sum;
                    }
                }else for(int x=0;x<w;++x){
                    float sum=0,weight=0;
                    for(int dx=-radius;dx<=radius;++dx){
                        const int xx=reflect(x+dx,w);
                        if(classes[xx]!=channel)continue;
                        const auto i=base+xx;const float a=k[dx+radius];
                        sum+=a*(norm[i]-(differences?green[i]:0.f));weight+=a;
                    }
                    dest[x]=sum;weights[size_t(y-start)*w+x]=weight;
                }
            }
        };
        struct Vertical {std::array<const float*,9> rows{};const float* support{};};
        auto fast_vertical=[&](int y,unsigned c){
            Vertical v;
            if(!vertical_support.empty()){
                v.support=vertical_support.data()+(support_slot(y)*3+c)*w;
                for(int dy=-4;dy<=4;++dy)v.rows[dy+4]=numer.data()+size_t(reflect(y+dy,h)-filter_lo)*w;
            }
            return v;
        };
        auto filtered=[&](int x,int y,unsigned c,bool differences,const Vertical& v){
            if(v.support){
                float sum=0;
                for(int tap=0;tap<9;++tap)sum+=k[tap]*v.rows[tap][x];
                return sum/std::max(v.support[x],1e-6f);
            }
            if(p!=6)return interpolate(x,y,c,differences);
            float sum=0,weight=0;
            for(int dy=-radius;dy<=radius;++dy){
                int yy=reflect(y+dy,h);
                auto i=size_t(yy-filter_lo)*w+x;
                sum+=k[dy+radius]*numer[i];
                weight+=k[dy+radius]*weights[i];
            }
            return sum/std::max(weight,1e-6f);
        };
        const int green_first=std::max(0,first-radius),green_stop=std::min(h,stop+radius);
        auto& energy=scratch.energy;auto& support=scratch.support;
        const int e_first=std::max(0,green_first-4),e_stop=std::min(h,green_stop+4);
        if(p==6&&edge&&std::min(w,h)>=6){
            for(int axis=0;axis<2;++axis){
                energy[axis].resize(size_t(e_stop-e_first)*w);
                support[axis].resize(size_t(e_stop-e_first)*w);
                for(int y=e_first;y<e_stop;++y){
                    float sum=0,count=0;
                    auto add=[&](int x,float factor){
                        x=reflect(x,w);
                        const int xx=x+axis, yy=y+1-axis;
                        if(xx<w&&yy<h&&color(x,y)==1&&color(xx,yy)==1){
                            sum+=factor*std::abs(norm[index(x,y)]-norm[index(xx,yy)]);
                            count+=factor;
                        }
                    };
                    for(int dx=-4;dx<=4;++dx)add(dx,1);
                    for(int x=0;x<w;++x){
                        auto i=size_t(y-e_first)*w+x;energy[axis][i]=sum;support[axis][i]=count;
                        if(x+1<w){add(x-4,-1);add(x+5,1);}
                    }
                }
            }
        }
        prepare(1,false,std::max(0,green_first-radius),std::min(h,green_stop+radius));
        for(int y=green_first;y<green_stop;++y){
            const auto filter=fast_vertical(y,1);
            for(int x=0;x<w;++x){
                auto j=index(x,y);
                if(color(x,y)==1){green[j]=norm[j];continue;}
                if(edge&&p==2&&std::min(w,h)>=5){
                    float l=sample(x-1,y),r=sample(x+1,y),t=sample(x,y-1),b=sample(x,y+1);
                    float dh=2*norm[j]-sample(x-2,y)-sample(x+2,y),dv=2*norm[j]-sample(x,y-2)-sample(x,y+2);
                    float wh=.004f+std::abs(l-r)+std::abs(dh),wv=.004f+std::abs(t-b)+std::abs(dv);
                    wh=1/(wh*wh);wv=1/(wv*wv);
                    green[j]=std::clamp((((l+r)*.5f+dh*.25f)*wh+((t+b)*.5f+dv*.25f)*wv)/(wh+wv),
                                        std::min({l,r,t,b})-.012f,std::max({l,r,t,b})+.012f);
                }else {
                    green[j]=filtered(x,y,1,false,filter);
                    if(energy[0].empty())continue;
                    float e[2]{}, weighted=0, total=0;
                    for(int axis=0;axis<2;++axis){
                        float sum=0,count=0;
                        for(int dy=-4;dy<=4;++dy){
                            auto i=size_t(reflect(y+dy,h)-e_first)*w+x;
                            sum+=energy[axis][i];count+=support[axis][i];
                        }
                        e[axis]=std::abs(sum)/std::max(count,81*.02f);
                        const auto& pair=opposing[y%6][x%6][axis];
                        const int a=pair[0],b=pair[1], coordinate=axis?x:y;
                        const int extent=axis?w:h;
                        if(a&&b&&coordinate>=a&&coordinate+b<extent){
                            float upper=norm[index(x-(axis?a:0),y-(axis?0:a))];
                            float lower=norm[index(x+(axis?b:0),y+(axis?0:b))];
                            const float d=float(a+b);
                            const float denom=.006f+std::abs(lower-upper)/d;
                            const float weight=1/(denom*denom);
                            weighted+=weight*(b*upper+a*lower)/d;total+=weight;
                        }
                    }
                    float direction=std::abs(e[0]-e[1])/std::max(e[0]+e[1],.012f);
                    float limit=.15f+.10f*std::clamp((std::min(e[0],e[1])-.06f)/.14f,0.f,1.f);
                    float confidence=std::clamp((direction-limit)/(.52f-limit),0.f,1.f);
                    if(total>0)green[j]+=(weighted/total-green[j])*confidence;
                }
            }
        }
        auto destination=[&](int x,int y){
            int X=(s.flip&1)?w-1-x:x,Y=(s.flip&2)?h-1-y:y;
            if(s.flip&4)std::swap(X,Y);
            return size_t(Y)*out.width+X;
        };
        for(int y=first;y<stop;++y)for(int x=0;x<w;++x){
            auto c=s.layout.at(x,y);
            auto q=destination(x,y);
            out.rgb[3*q+1]=green[index(x,y)];
            if(s.dn[size_t(y)*s.stride+x]>=s.white[c]-1)out.clipping[q]=uint8_t(1u<<rgb(c));
        }
        for(unsigned ch:{0u,2u}){
            prepare(ch,edge,std::max(0,first-radius),std::min(h,stop+radius));
            for(int y=first;y<stop;++y){
                const auto filter=fast_vertical(y,ch);
                for(int x=0;x<w;++x){
                    auto j=index(x,y);
                    out.rgb[3*destination(x,y)+ch]=color(x,y)==ch?norm[j]:
                        filtered(x,y,ch,edge,filter)+(edge?green[j]:0);
                }
            }
        }
        if(trace){
            for(size_t Y=trace->y;Y<size_t(trace->y)+trace->height;++Y)
                for(size_t X=trace->x;X<size_t(trace->x)+trace->width;++X){
                    int x=int(X),y=int(Y);if(s.flip&4)std::swap(x,y);
                    if(s.flip&1)x=w-1-x;
                    if(s.flip&2)y=h-1-y;
                    if(y<first||y>=stop)continue;
                    const auto q=(Y-trace->y)*trace->width+X-trace->x;
                    trace->normalized_wb[q]=norm[index(x,y)];
                    std::copy_n(out.rgb.data()+3*(Y*out.width+X),3,trace->demosaiced.data()+3*q);
                }
        }
        if(stages)scratch.interpolate+=seconds(time);
    };
    const auto strip_start=Clock::now();
    {
        // Each job owns its output rows in original coordinates (orientation is
        // one-to-one), with a read-only halo and independent scratch per worker.
        std::vector<Scratch> scratch(worker_count);
        if(worker_count==1){
            for(int first=0;first<h;first+=strip_rows){check();process_strip(first,scratch[0]);}
        }else{
            std::atomic<int> next{0};
            std::atomic<bool> stop{false};
            std::mutex gate;
            std::exception_ptr failure;
            auto worker=[&](unsigned index){
                try {
                    while(!stop.load(std::memory_order_relaxed)){
                        const int job=next.fetch_add(1,std::memory_order_relaxed);
                        if(job>=strips)break;
                        if(cancelled){std::lock_guard lock(gate);check();}
                        process_strip(job*strip_rows,scratch[index]);
                    }
                }catch(...){
                    std::lock_guard lock(gate);
                    if(!failure)failure=std::current_exception();
                    stop.store(true,std::memory_order_relaxed);
                }
            };
            // Preserve scoped joins (including partial thread-start failure)
            // on AppleClang toolchains that do not provide std::jthread.
            {
                struct JoiningPool {
                    std::vector<std::thread> threads;
                    ~JoiningPool() {
                        for(auto& thread:threads)if(thread.joinable())thread.join();
                    }
                } pool;
                pool.threads.reserve(worker_count-1);
                for(unsigned i=1;i<worker_count;++i)pool.threads.emplace_back(worker,i);
                worker(0);
            }
            if(failure)std::rethrow_exception(failure);
        }
        if(stages){
            stages->workers_used=worker_count;
            stages->strip_scratch_estimated_bytes=scratch_per_worker*worker_count;
            for(auto& local:scratch){stages->normalize+=local.normalize;stages->interpolate+=local.interpolate;}
        }
    }
    if(stages)stages->strip_wall+=seconds(strip_start);
    if(owned){
        if(stages)stages->consumed_dn_bytes=owned->dn.capacity()*sizeof(uint16_t);
        std::vector<uint16_t>().swap(owned->dn);
    }
    auto time=Clock::now();
    // Conservative probe, distinct from Studio's Gaussian + distant-ratio method:
    // only modify an observed clipped channel, never a pixel with a clipped
    // guide in the nearest neighborhood. Retain raw mask and guide color.
    if(highlight_mode==HighlightMode::studio) studio_highlights(out,s,recovery,cancelled);
    else if(recovery>0&&std::any_of(out.clipping.begin(),out.clipping.end(),[](auto v){return v!=0;})){
        const int cols=int(out.width),rows=int(out.height),radius_h=4;
        const size_t row_size=out.width*3;
        std::vector<float> earlier,window;
        for(int top=0;top<rows;top+=64){
            check();
            const int bottom=std::min(rows,top+64),lo=std::max(0,top-radius_h),hi=std::min(rows,bottom+radius_h);
            window.resize(size_t(hi-lo)*row_size);
            if(top>lo)std::copy(earlier.begin(),earlier.end(),window.begin());
            std::copy(out.rgb.begin()+size_t(top)*row_size,out.rgb.begin()+size_t(hi)*row_size,
                      window.begin()+size_t(top-lo)*row_size);
            earlier.assign(window.begin()+size_t(std::max(0,bottom-radius_h)-lo)*row_size,
                           window.begin()+size_t(bottom-lo)*row_size);
            for(int y=top;y<bottom;++y)for(int x=0;x<cols;++x){
                auto q=size_t(y)*cols+x;auto flags=out.clipping[q];
                if(!flags)continue;
                int channel=(flags&1)?0:(flags&2)?1:2;
                int guide=channel==1?0:1;
                uint8_t guide_mask=uint8_t(1<<guide), reject=uint8_t(guide_mask|flags);
                bool near_guide_clip=false, near_guide_sample=false;
                for(int dy=-2;dy<=2;++dy)for(int dx=-2;dx<=2;++dx){
                    if(x+dx<0||x+dx>=cols||y+dy<0||y+dy>=rows)continue;
                    const auto sample_mask=out.clipping[size_t(y+dy)*cols+x+dx];
                    near_guide_clip|=(sample_mask&guide_mask)!=0;
                    near_guide_sample|=(dx!=0||dy!=0)&&sample_mask==0;
                }
                if(near_guide_clip||!near_guide_sample)continue;
                float sum=0,square=0;int n=0;
                for(int j=std::max(lo,y-radius_h);j<std::min(hi,y+radius_h+1);++j)
                    for(int i=std::max(0,x-radius_h);i<std::min(cols,x+radius_h+1);++i){
                        if(out.clipping[size_t(j)*cols+i]&reject)continue;
                        const auto* pix=window.data()+size_t(j-lo)*row_size+3*i;
                        if(pix[channel]>.025f&&pix[guide]>.04f){
                            float r=std::clamp(pix[channel]/pix[guide],.24f,4.f);
                            sum+=r;square+=r*r;++n;
                        }
                    }
                if(n<12)continue;
                float mean=sum/n;
                if(square/n-mean*mean>(mean*.13f)*(mean*.13f))continue;
                auto* z=out.rgb.data()+3*q;
                z[channel]+=recovery*std::clamp(mean*z[guide]-z[channel],0.f,.65f);
            }
        }
    }
    if(stages)stages->highlight+=seconds(time);
    if(trace)
        for(size_t y=0;y<trace->height;++y)
            std::copy_n(out.rgb.data()+3*((y+trace->y)*out.width+trace->x),size_t(trace->width)*3,
                        trace->post_highlight.data()+3*y*trace->width);
    time=Clock::now();
    for(size_t y=0;y<out.height;++y){
        if(y%64==0)check();
        for(size_t x=0;x<out.width;++x){
            float* z=out.rgb.data()+3*(y*out.width+x);
            const std::array<float,3> cam{z[0],z[1],z[2]};
            for(int ch=0;ch<3;++ch) z[ch]=float(matrix[ch][0])*cam[0]+float(matrix[ch][1])*cam[1]+float(matrix[ch][2])*cam[2];
        }
    }
    if(stages)stages->color+=seconds(time);
    return out;
}
SceneFrame develop(const SensorFrame& s,bool edge,Stages* stages,const std::function<bool()>& cancelled,
                   float recovery,HighlightMode mode,StageTrace* trace,CpuOptions cpu){
    return develop_impl(s,nullptr,edge,stages,cancelled,recovery,mode,trace,cpu);
}
SceneFrame develop_owned(SensorFrame&& s,bool edge,Stages* stages,const std::function<bool()>& cancelled,
                         float recovery,HighlightMode mode,StageTrace* trace,CpuOptions cpu){
    return develop_impl(s,&s,edge,stages,cancelled,recovery,mode,trace,cpu);
}
}
