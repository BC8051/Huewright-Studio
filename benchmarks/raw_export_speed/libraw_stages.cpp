// LibRaw's own stages for one RAW, timed from its progress callbacks (Studio 2.5 export speed, 2026-12-22).
//
// Build against the LibRaw that the patched RawPy wheel is built from (RawPy 0.28.0 source with
// scripts/patches/libraw-0.22.2-xtrans-wavefront.patch applied in external/LibRaw, configured with OpenMP into
// external/b):
//   g++ -O2 -fopenmp libraw_stages.cpp -I external/LibRaw external/b/libraw.a -lz -o libraw_stages
// Run:   ./libraw_stages PHOTO.RAF QUALITY THREADS [OUT.bin]
//   QUALITY -1 = LibRaw's default (three X-Trans passes), 2 = one pass; OUT.bin receives the RGB16 frame.
// The develop settings are Huewright's Legacy ones (camera white balance, blend highlights, linear ProPhoto, 16 bit).
// "Pre-interpolating" is the interval that contains the interpolation. The hash is FNV-1a over the frame.
#include <libraw/libraw.h>
#include <omp.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
static double t0,last; static std::map<std::string,double> T; static std::string cur="start";
static int cb(void*,enum LibRaw_progress p,int it,int){ if(it!=0) return 0; double n=omp_get_wtime(); T[cur]+=n-last; last=n; cur=LibRaw::strprogress(p); return 0;}
static uint64_t h(const unsigned char*d,size_t n){uint64_t x=1469598103934665603ull;for(size_t i=0;i<n;i+=1){x^=d[i];x*=1099511628211ull;}return x;}
int main(int c,char**v){ int q=atoi(v[2]);int th=atoi(v[3]);omp_set_num_threads(th);
 LibRaw R; auto&o=R.imgdata.params;o.use_camera_wb=1;o.no_auto_bright=1;o.highlight=2;o.output_bps=16;o.gamm[0]=o.gamm[1]=1;o.output_color=4;if(q>=0)o.user_qual=q;
 double a=omp_get_wtime(); if(R.open_file(v[1]))return 1; double b=omp_get_wtime(); if(R.unpack())return 2; double d=omp_get_wtime();
 R.set_progress_handler(cb,0); last=omp_get_wtime(); R.dcraw_process(); double e=omp_get_wtime(); T[cur]+=e-last; int err; auto*m=R.dcraw_make_mem_image(&err); double f=omp_get_wtime();
 printf("q%d thr%d open %.2f unpack %.2f process %.2f copy %.2f total %.2f hash %016llx\n",q,th,b-a,d-b,e-d,f-e,f-a,(unsigned long long)h(m->data,m->data_size));
 for(auto&k:T) if(k.second>.03) printf("    %-34s %.2f\n",k.first.c_str(),k.second); if(c>4){FILE*g=fopen(v[4],"wb");fwrite(m->data,1,m->data_size,g);fclose(g);printf("%dx%d\n",m->width,m->height);} }
