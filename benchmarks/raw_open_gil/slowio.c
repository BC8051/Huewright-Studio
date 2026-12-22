// LD_PRELOAD shim: every read() on a file whose path contains "/slow/" sleeps SLOWIO_US microseconds,
// simulating a slow external disk. Python releases the GIL around read(); code that does not, holds it.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdarg.h>
#include <string.h>
#include <stdlib.h>
#include <unistd.h>
#include <sys/types.h>
static unsigned char slow[65536];
static int us=-1;
static void mark(int fd,const char*p){ if(fd>=0&&fd<65536) slow[fd]=(p&&strstr(p,"/slow/"))?1:0; }
static void nap(int fd){ if(us<0){const char*e=getenv("SLOWIO_US");us=e?atoi(e):1000;} if(fd>=0&&fd<65536&&slow[fd]&&us>0) usleep(us); }
#define OPENF(name) int name(const char*p,int f,...){ static int(*r)(const char*,int,...); if(!r) r=dlsym(RTLD_NEXT,#name); mode_t m=0; if(f&O_CREAT){va_list a;va_start(a,f);m=va_arg(a,int);va_end(a);} int fd=r(p,f,m); mark(fd,p); return fd; }
OPENF(open) OPENF(open64)
int openat(int d,const char*p,int f,...){ static int(*r)(int,const char*,int,...); if(!r) r=dlsym(RTLD_NEXT,"openat"); mode_t m=0; if(f&O_CREAT){va_list a;va_start(a,f);m=va_arg(a,int);va_end(a);} int fd=r(d,p,f,m); mark(fd,p); return fd; }
int openat64(int d,const char*p,int f,...){ static int(*r)(int,const char*,int,...); if(!r) r=dlsym(RTLD_NEXT,"openat64"); mode_t m=0; if(f&O_CREAT){va_list a;va_start(a,f);m=va_arg(a,int);va_end(a);} int fd=r(d,p,f,m); mark(fd,p); return fd; }
ssize_t read(int fd,void*b,size_t n){ static ssize_t(*r)(int,void*,size_t); if(!r) r=dlsym(RTLD_NEXT,"read"); nap(fd); return r(fd,b,n); }
ssize_t pread64(int fd,void*b,size_t n,off_t o){ static ssize_t(*r)(int,void*,size_t,off_t); if(!r) r=dlsym(RTLD_NEXT,"pread64"); nap(fd); return r(fd,b,n,o); }
int close(int fd){ static int(*r)(int); if(!r) r=dlsym(RTLD_NEXT,"close"); if(fd>=0&&fd<65536) slow[fd]=0; return r(fd); }
#include <stdio.h>
#define FOPENF(name) FILE* name(const char*p,const char*m){ static FILE*(*r)(const char*,const char*); if(!r) r=dlsym(RTLD_NEXT,#name); FILE*f=r(p,m); if(f) mark(fileno(f),p); return f; }
FOPENF(fopen) FOPENF(fopen64)
size_t fread(void*b,size_t s,size_t n,FILE*f){ static size_t(*r)(void*,size_t,size_t,FILE*); if(!r) r=dlsym(RTLD_NEXT,"fread"); nap(fileno(f)); return r(b,s,n,f); }
int fseek(FILE*f,long o,int w){ static int(*r)(FILE*,long,int); if(!r) r=dlsym(RTLD_NEXT,"fseek"); nap(fileno(f)); return r(f,o,w); }
int fseeko64(FILE*f,off_t o,int w){ static int(*r)(FILE*,off_t,int); if(!r) r=dlsym(RTLD_NEXT,"fseeko64"); nap(fileno(f)); return r(f,o,w); }
int fclose(FILE*f){ static int(*r)(FILE*); if(!r) r=dlsym(RTLD_NEXT,"fclose"); int fd=fileno(f); if(fd>=0&&fd<65536) slow[fd]=0; return r(f); }
