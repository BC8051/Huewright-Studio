#include "tonerelay/compat_display.hpp"
#include "tonerelay/compat_highlight.hpp"
#include "tonerelay/decoder.hpp"
#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>
#include <pybind11/stl/filesystem.h>
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <memory>
#include <mutex>
#include <optional>
#include <stdexcept>

namespace py = pybind11;
namespace {
using Gains = std::array<float,4>;
struct CancelToken {
    std::atomic_bool stop{false};
    void cancel() { stop.store(true,std::memory_order_relaxed); }
    bool cancelled() const { return stop.load(std::memory_order_relaxed); }
};
using Token = std::shared_ptr<CancelToken>;
void check(const Token& token) {
    if (token && token->cancelled()) throw std::runtime_error("cancelled");
}

struct Grid {
    size_t w,h;
    Grid(size_t width,size_t height,int side): w(width),h(height) {
        if (side<0 || side>20000) throw std::invalid_argument("preview_side must be 0..20000");
        if (side && size_t(side)<std::max(w,h)) {
            const double scale=double(side)/std::max(w,h);
            w=std::max<size_t>(1,std::lround(w*scale));
            h=std::max<size_t>(1,std::lround(h*scale));
        }
    }
    template<class T> py::array_t<T> image() const {
        return py::array_t<T>({py::ssize_t(h),py::ssize_t(w),py::ssize_t(3)});
    }
    template<class T> py::array_t<T> plane() const {
        return py::array_t<T>({py::ssize_t(h),py::ssize_t(w)});
    }
    static size_t center(size_t i,size_t src,size_t dst) { return (2*i+1)*src/(2*dst); }
};

// No Python objects or borrowed buffers live in the native caches. A scene
// retains the small tone reference, not the session's full sensor allocation.
class NativeScene {
    std::shared_ptr<const tr::EmbeddedPreview> preview;
    std::timed_mutex tone_mutex;
    std::optional<tr::ToneState> automatic,manual;
    double manual_ev{};

    tr::ToneState tone(std::optional<double> ev,float shadows,const Token& cancel) {
        std::unique_lock lock(tone_mutex,std::defer_lock);
        while (!lock.try_lock_for(std::chrono::milliseconds(25))) check(cancel);
        check(cancel);
        auto& cache=ev?manual:automatic;
        if (!cache || (ev && *ev!=manual_ev)) {
            cache=tr::prepare_tone(frame,preview->rgb,preview->width,preview->height,ev);
            if(ev)manual_ev=*ev;
        }
        auto result=*cache;
        result.shadows=shadows;
        return result;
    }

public:
    tr::SceneFrame frame;
    tr::Stages stages;
    explicit NativeScene(std::shared_ptr<const tr::EmbeddedPreview> ref):preview(std::move(ref)) {}

    py::array_t<uint16_t> render(std::optional<double> ev,float shadows,int side,const Token& cancel) {
        if ((ev && !std::isfinite(*ev)) || !std::isfinite(shadows) || shadows<0 || shadows>1)
            throw std::invalid_argument("expected finite EV and shadows in [0,1]");
        check(cancel);
        const Grid grid(frame.width,frame.height,side);
        auto out=grid.image<uint16_t>();
        auto* pixels=out.mutable_data();
        {
            py::gil_scoped_release unlocked;
            const auto state=tone(ev,shadows,cancel);
            const bool reduced=grid.w!=frame.width;
            std::vector<float> row(reduced?3*grid.w:0);
            for (size_t y=0;y<grid.h;++y) {
                check(cancel);
                const size_t sy=Grid::center(y,frame.height,grid.h);
                const float* src=frame.rgb.data()+3*sy*frame.width;
                // Same full-frame global fit as export. A preview is an exact
                // center sample, not a second exposure fit or a reduced RAW.
                if (reduced) {
                    for (size_t x=0;x<grid.w;++x)
                        std::copy_n(src+3*Grid::center(x,frame.width,grid.w),3,row.data()+3*x);
                    src=row.data();
                }
                tr::display_row(state,{src,3*grid.w},{pixels+3*y*grid.w,3*grid.w});
            }
            check(cancel);
        }
        return out;
    }

    py::dict diagnostics(int side,const Token& cancel) const {
        check(cancel);
        const Grid grid(frame.width,frame.height,side);
        auto scene=grid.image<float>();
        auto observed=grid.plane<uint8_t>(),inferred=grid.plane<uint8_t>(),flags=grid.plane<uint8_t>();
        auto* rgb=scene.mutable_data();
        auto* obs=observed.mutable_data();
        auto* inf=inferred.mutable_data();
        auto* status=flags.mutable_data();
        size_t measured=0,estimated=0,partial=0,full=0,recovered=0,unreliable=0;
        {
            py::gil_scoped_release unlocked;
            for (size_t y=0;y<grid.h;++y) {
                check(cancel);
                const auto sy=Grid::center(y,frame.height,grid.h);
                for (size_t x=0;x<grid.w;++x) {
                    const auto sx=Grid::center(x,frame.width,grid.w);
                    const auto i=y*grid.w+x;
                    std::copy_n(frame.rgb.data()+3*(sy*frame.width+sx),3,rgb+3*i);
                    // Pool masks, not FP32 values. A rare clipped site should
                    // still be visible at fit-to-window. Counts are full size.
                    unsigned o=0,a=0,f=0;
                    for (size_t yy=y*frame.height/grid.h;yy<(y+1)*frame.height/grid.h;++yy) {
                        for (size_t xx=x*frame.width/grid.w;xx<(x+1)*frame.width/grid.w;++xx) {
                            const size_t j=yy*frame.width+xx;
                            const auto b=frame.highlight_flags[j];
                            o|=frame.clipping[j]; a|=frame.inferred_clipping[j]; f|=b;
                            measured+=frame.clipping[j]!=0;
                            estimated+=frame.inferred_clipping[j]!=0;
                            partial+=(b&1)!=0; full+=(b&2)!=0;
                            recovered+=(b&4)!=0; unreliable+=(b&8)!=0;
                        }
                    }
                    obs[i]=uint8_t(o); inf[i]=uint8_t(a); status[i]=uint8_t(f);
                }
            }
            check(cancel);
        }
        py::dict counts;
        counts["observed"]=measured; counts["inferred"]=estimated; counts["partial"]=partial;
        counts["full"]=full; counts["recovered"]=recovered; counts["unreliable"]=unreliable;
        py::dict result;
        result["scene"]=scene; result["observed"]=observed; result["inferred"]=inferred;
        result["flags"]=flags; result["counts"]=counts;
        result["width"]=frame.width; result["height"]=frame.height;
        result["color_space"]=frame.color_space; result["white_point"]=frame.white_point;
        result["domain"]="scene-linear"; result["workers_used"]=stages.workers_used;
        return result;
    }
};

class RawSession {
    std::shared_ptr<tr::EmbeddedPreview> preview=std::make_shared<tr::EmbeddedPreview>();
    tr::DecodeStages times{};
    tr::SensorFrame sensor;
    Gains as_shot;
    std::timed_mutex develop_mutex;
public:
    explicit RawSession(const std::filesystem::path& path) {
        if (path.empty() || path.native().find(std::filesystem::path::value_type{})!=std::filesystem::path::string_type::npos)
            throw std::invalid_argument("invalid RAW file path");
        if (!tr::studio_highlight_available()) throw std::runtime_error("viewer needs OpenCV compatibility support");
        py::gil_scoped_release unlocked;
        sensor=tr::decode(path,&times,preview.get());
        as_shot=sensor.wb;
    }

    py::dict metadata() const {
        const auto& s=sensor;
        const size_t w=(s.flip&4)?s.height:s.width,h=(s.flip&4)?s.width:s.height;
        const auto p=s.layout.period();
        py::dict d;
        d["make"]=s.make; d["model"]=s.model; d["width"]=w; d["height"]=h; d["size"]=py::make_tuple(w,h);
        d["active_size"]=py::make_tuple(s.width,s.height); d["raw_size"]=py::make_tuple(s.raw_width,s.raw_height);
        d["offset"]=py::make_tuple(s.left,s.top); d["flip"]=s.flip; d["stride"]=s.stride;
        d["cfa"]=s.layout.type==tr::Cfa::xtrans?"X-Trans":"Bayer";
        d["phase"]=std::vector<uint8_t>(s.layout.phase.begin(),s.layout.phase.begin()+p*p);
        d["period"]=p; d["black"]=s.black; d["white"]=s.white;
        // Never read the temporary WB override from a concurrent develop().
        d["wb"]=as_shot; d["xyz_to_camera"]=s.xyz_to_camera;
        d["iso"]=s.iso; d["shutter"]=s.shutter; d["aperture"]=s.aperture; d["bit_depth"]=s.bit_depth;
        d["decoder"]=s.decoder; d["unpacker"]=s.unpacker; d["container"]=s.container;
        d["preview_size"]=py::make_tuple(preview->width,preview->height);
        d["unpack_s"]=times.unpack; d["dn_bytes"]=s.dn.size()*sizeof(uint16_t);
        return d;
    }

    py::dict cfa(int side) const {
        if (side<0 || side>20000) throw std::invalid_argument("preview_side must be 0..20000");
        const size_t w=side?std::min(sensor.width,size_t(side)):sensor.width;
        const size_t h=side?std::min(sensor.height,size_t(side)):sensor.height;
        const size_t left=(sensor.width-w)/2,top=(sensor.height-h)/2;
        const Grid grid(w,h,0);
        auto dn=grid.plane<uint16_t>();
        auto classes=grid.plane<uint8_t>();
        auto* values=dn.mutable_data();
        auto* channels=classes.mutable_data();
        {
            py::gil_scoped_release unlocked;
            for(size_t y=0;y<h;++y) {
                std::copy_n(sensor.dn.data()+(top+y)*sensor.stride+left,w,values+y*w);
                for(size_t x=0;x<w;++x)channels[y*w+x]=uint8_t(sensor.layout.at(left+x,top+y));
            }
        }
        py::dict d;
        d["dn"]=dn; d["classes"]=classes; d["origin"]=py::make_tuple(left,top);
        return d;
    }

    std::shared_ptr<NativeScene> develop(const std::string& method,float recovery,
                                         const std::optional<Gains>& wb,unsigned threads,
                                         const Token& cancel) {
        if (method!="edge" && method!="linear") throw std::invalid_argument("expected edge or linear demosaic");
        if (threads<1 || threads>8) throw std::invalid_argument("threads must be 1..8");
        if (!std::isfinite(recovery) || recovery<0 || recovery>1)
            throw std::invalid_argument("recovery must be in [0,1]");
        if (wb) for (float v:*wb) if (!std::isfinite(v) || v<=0 || v>64)
            throw std::invalid_argument("WB gains must be in (0,64]");
        auto result=std::make_shared<NativeScene>(preview);
        {
            // Release the GIL before waiting for the per-session lock. Cancel
            // from another Python thread requires neither mutex nor callback.
            py::gil_scoped_release unlocked;
            std::unique_lock lock(develop_mutex,std::defer_lock);
            while (!lock.try_lock_for(std::chrono::milliseconds(25))) check(cancel);
            check(cancel);
            struct RestoreWB {
                tr::SensorFrame& sensor;
                Gains original;
                ~RestoreWB(){sensor.wb=original;}
            } guard{sensor,as_shot};
            sensor.wb=wb.value_or(as_shot);
            const auto cancelled=[&]{return cancel && cancel->cancelled();};
            // Borrow DN through develop(), never move it or replicate it.
            result->frame=tr::develop(sensor,method=="edge",&result->stages,cancelled,recovery,
                                      tr::HighlightMode::studio,nullptr,tr::CpuOptions{threads,73,false});
            check(cancel);
        }
        return result;
    }
};
}

void bind_viewer_session(py::module_& m) {
    py::class_<CancelToken,Token>(m,"CancelToken")
        .def(py::init<>())
        .def("cancel",&CancelToken::cancel)
        .def_property_readonly("cancelled",&CancelToken::cancelled);
    py::class_<NativeScene,std::shared_ptr<NativeScene>>(m,"NativeScene")
        .def_property_readonly("width",[](const NativeScene& s){return s.frame.width;})
        .def_property_readonly("height",[](const NativeScene& s){return s.frame.height;})
        .def_property_readonly("workers_used",[](const NativeScene& s){return s.stages.workers_used;})
        .def("render",&NativeScene::render,py::arg("ev")=std::nullopt,py::arg("shadows")=0.f,
             py::arg("preview_side")=0,py::arg("cancel")=Token{},
             "Packed RGB16 sRGB. Nonzero preview_side samples the same full-frame tone.")
        .def("diagnostics",&NativeScene::diagnostics,py::arg("preview_side")=1024,py::arg("cancel")=Token{},
             "Sampled linear RGB, bitwise-OR masks, full-resolution diagnostic counts.");
    py::class_<RawSession>(m,"RawSession")
        .def(py::init<const std::filesystem::path&>())
        .def("metadata",&RawSession::metadata)
        .def("cfa",&RawSession::cfa,py::arg("preview_side")=1024,
             "Unrotated 1:1 center crop in active sensor coordinates. Zero selects all DN.")
        .def("develop",&RawSession::develop,py::arg("method")="edge",py::arg("recovery")=.8f,
             py::arg("wb")=std::nullopt,py::arg("threads")=4,py::arg("cancel")=Token{});
}
