// Offline VideoToolbox check for a Mac guest. No microphone, camera, network or files.
// Public C ABI, dynamically linked so a Windows builder does not need Apple's SDK.
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

typedef void *Ref;
typedef uint32_t U;
typedef int32_t Status;
typedef struct { int64_t value; int32_t scale; U flags; int64_t epoch; } Time;
_Static_assert(sizeof(Time)==24, "CMTime layout");
typedef void (*Encoder)(Ref,Ref,Status,U,Ref);
typedef void (*Decoder)(Ref,Ref,Status,U,Ref,Time,Time);
typedef struct { Decoder output; Ref context; } Callbacks;
static Ref sym(const char *name) {
    Ref p=dlsym(RTLD_DEFAULT,name);
    if(!p){ fprintf(stderr,"Missing %s\n",name); exit(2); }
    return p;
}
#define API(R,name,...) static R (*name)(__VA_ARGS__)
#define GET(name) name=sym(#name)
#define KEY(name) (*(Ref *)sym(#name))
#define CHECK(expr) do { Status err_=(expr); if(err_){ \
    fprintf(stderr,"line %d: %s returned %d\n",__LINE__,#expr,err_); exit(3); } } while(0)
API(Ref,CFRetain,Ref);
API(void,CFRelease,Ref);
API(Ref,CFNumberCreate,Ref,int,const void *);
API(Ref,CFDictionaryCreate,Ref,const Ref *,const Ref *,long,Ref,Ref);
API(unsigned char,CFBooleanGetValue,Ref);
API(Status,CVPixelBufferCreate,Ref,size_t,size_t,U,Ref,Ref *);
API(Status,CVPixelBufferLockBaseAddress,Ref,uint64_t);
API(Status,CVPixelBufferUnlockBaseAddress,Ref,uint64_t);
API(size_t,CVPixelBufferGetBytesPerRowOfPlane,Ref,size_t);
API(Ref,CVPixelBufferGetBaseAddressOfPlane,Ref,size_t);
API(size_t,CVPixelBufferGetWidth,Ref);
API(size_t,CVPixelBufferGetHeight,Ref);
API(Ref,CMSampleBufferGetFormatDescription,Ref);
API(size_t,CMSampleBufferGetTotalSampleSize,Ref);
API(Status,VTCompressionSessionCreate,Ref,int32_t,int32_t,U,Ref,Ref,Ref,Encoder,Ref,Ref *);
API(Status,VTCompressionSessionEncodeFrame,Ref,Ref,Time,Time,Ref,Ref,U *);
API(Status,VTCompressionSessionCompleteFrames,Ref,Time);
API(void,VTCompressionSessionInvalidate,Ref);
API(Status,VTSessionSetProperty,Ref,Ref,Ref);
API(Status,VTSessionCopyProperty,Ref,Ref,Ref,Ref *);
API(Status,VTDecompressionSessionCreate,Ref,Ref,Ref,Ref,const Callbacks *,Ref *);
API(Status,VTDecompressionSessionDecodeFrame,Ref,Ref,U,Ref,U *);
API(Status,VTDecompressionSessionFinishDelayedFrames,Ref);
API(Status,VTDecompressionSessionWaitForAsynchronousFrames,Ref);
API(void,VTDecompressionSessionInvalidate,Ref);
static void init(void){
    const char *names[]={"CoreFoundation","CoreVideo","CoreMedia","VideoToolbox"};
    for(int i=0;i<4;i++){
        char path[196];
        snprintf(path,sizeof(path),"/System/Library/Frameworks/%s.framework/%s",names[i],names[i]);
        if(!dlopen(path,RTLD_NOW|RTLD_GLOBAL)){ fprintf(stderr,"%s\n",dlerror()); exit(2); }
    }
    GET(CFRetain); GET(CFRelease); GET(CFNumberCreate); GET(CFBooleanGetValue);
    GET(CFDictionaryCreate);
    GET(CVPixelBufferCreate); GET(CVPixelBufferLockBaseAddress); GET(CVPixelBufferUnlockBaseAddress);
    GET(CVPixelBufferGetBytesPerRowOfPlane); GET(CVPixelBufferGetBaseAddressOfPlane);
    GET(CVPixelBufferGetWidth); GET(CVPixelBufferGetHeight);
    GET(CMSampleBufferGetFormatDescription); GET(CMSampleBufferGetTotalSampleSize);
    GET(VTCompressionSessionCreate); GET(VTCompressionSessionEncodeFrame);
    GET(VTCompressionSessionCompleteFrames); GET(VTCompressionSessionInvalidate);
    GET(VTSessionSetProperty); GET(VTSessionCopyProperty); GET(VTDecompressionSessionCreate);
    GET(VTDecompressionSessionDecodeFrame); GET(VTDecompressionSessionFinishDelayedFrames);
    GET(VTDecompressionSessionWaitForAsynchronousFrames); GET(VTDecompressionSessionInvalidate);
}
enum { FPS=30, COUNT=180, WARMUP=30 };
typedef struct { Ref sample; double scheduled, sent, encoded; size_t w,h; } Frame;
static double now(void){ return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)/1e6; }
static void encoded(Ref context,Ref source,Status rc,U flags,Ref sample){
    (void)context;
    Frame *slot=source;
    if(slot && !rc && !(flags&2) && sample){
        slot->encoded=now();
        slot->sample=CFRetain(sample);
    }
}
static void decoded(Ref context,Ref source,Status rc,U flags,Ref image,Time pts,Time dur){
    (void)context; (void)pts; (void)dur;
    Frame *slot=source;
    if(slot && !rc && !(flags&2) && image){
        slot->w=CVPixelBufferGetWidth(image);
        slot->h=CVPixelBufferGetHeight(image);
    }
}
static const char *hardware(Ref session,Ref key){
    Ref value=NULL;
    if(VTSessionCopyProperty(session,key,NULL,&value) || !value) return "unknown";
    int hw=CFBooleanGetValue(value);
    CFRelease(value);
    return hw ? "yes" : "no";
}
static void number(Ref s,Ref key,int32_t n){
    Ref val=CFNumberCreate(NULL,3,&n); // kCFNumberSInt32Type
    CHECK(VTSessionSetProperty(s,key,val));
    CFRelease(val);
}
static Ref scene(int w,int h,int i){
    Ref p=NULL;
    CHECK(CVPixelBufferCreate(NULL,w,h,0x34323076,NULL,&p)); // NV12 video range
    CHECK(CVPixelBufferLockBaseAddress(p,0));
    uint8_t *y=CVPixelBufferGetBaseAddressOfPlane(p,0), *uv=CVPixelBufferGetBaseAddressOfPlane(p,1);
    size_t dy=CVPixelBufferGetBytesPerRowOfPlane(p,0), duv=CVPixelBufferGetBytesPerRowOfPlane(p,1);
    if(!y || !uv || dy<(size_t)w || duv<(size_t)w) exit(4);
    for(int r=0;r<h;r++){
        for(int x=0;x<w;x++){
            int row=(r+4*i)%h, col=(x+i)%w;
            int text=(row%32<10 && col%16<12 && col<w*3/4);
            y[r*dy+x]=text ? 48 : 150+((row/10+col/8)&63);
        }
        if(r<h/2) memset(uv+r*duv,128,w);
    }
    CHECK(CVPixelBufferUnlockBaseAddress(p,0));
    return p;
}
static int cmp(const void *a,const void *b){
    double aa=*(const double *)a,bb=*(const double *)b;
    return (aa>bb)-(aa<bb);
}
int main(int argc,char **argv){
    if((argc!=2 && argc!=3) || (strcmp(argv[1],"720") && strcmp(argv[1],"1080"))) return 1;
    const char *mode=argc==3 ? argv[2] : "auto";
    int required=!strcmp(mode,"hardware"), bounded=!strcmp(mode,"bounded");
    int drain=!strcmp(mode,"drain");
    if(!required && !bounded && !drain && strcmp(mode,"auto")) return 1;
    int h=atoi(argv[1]), w=h*16/9;
    init();
    Ref enc=NULL,dec=NULL;
    Frame f[COUNT]={0};
    printf("mode=%s height=%d\n",mode,h);
    Ref spec=NULL;
    if(required){
        Ref key=KEY(kVTVideoEncoderSpecification_RequireHardwareAcceleratedVideoEncoder);
        Ref yes=KEY(kCFBooleanTrue);
        spec=CFDictionaryCreate(NULL,&key,&yes,1,sym("kCFTypeDictionaryKeyCallBacks"),
                                sym("kCFTypeDictionaryValueCallBacks"));
        if(!spec) return 7;
    }
    Status created=VTCompressionSessionCreate(NULL,w,h,0x61766331,spec,NULL,NULL,encoded,NULL,&enc);
    if(spec) CFRelease(spec);
    if(created){ printf("create_status=%d\n",created); return 8; }
    CHECK(VTSessionSetProperty(enc,KEY(kVTCompressionPropertyKey_RealTime),KEY(kCFBooleanTrue)));
    CHECK(VTSessionSetProperty(enc,KEY(kVTCompressionPropertyKey_AllowFrameReordering),KEY(kCFBooleanFalse)));
    number(enc,KEY(kVTCompressionPropertyKey_ExpectedFrameRate),FPS);
    number(enc,KEY(kVTCompressionPropertyKey_AverageBitRate),h==720 ? 2500000 : 4500000);
    number(enc,KEY(kVTCompressionPropertyKey_MaxKeyFrameInterval),60);
    if(bounded) number(enc,KEY(kVTCompressionPropertyKey_MaxFrameDelayCount),0);
    double start=now();
    for(int i=0;i<COUNT;i++){
        f[i].scheduled=start+1000.*i/FPS;
        double left=f[i].scheduled-now();
        if(left>0) usleep((unsigned)(left*1000));
        Ref p=scene(w,h,i);
        f[i].sent=now();
        CHECK(VTCompressionSessionEncodeFrame(enc,p,(Time){i,FPS,1,0},(Time){1,FPS,1,0},NULL,&f[i],NULL));
        CFRelease(p);
        if(drain) CHECK(VTCompressionSessionCompleteFrames(enc,(Time){i,FPS,1,0}));
    }
    CHECK(VTCompressionSessionCompleteFrames(enc,(Time){0}));
    double elapsed=now()-start, latency[COUNT];
    int n=0,late=0;
    size_t bytes=0;
    for(int i=0;i<COUNT;i++){
        if(!f[i].sample){ fprintf(stderr,"missing encoded frame %d\n",i); return 5; }
        bytes+=CMSampleBufferGetTotalSampleSize(f[i].sample);
        if(i>=WARMUP){
            latency[n++]=f[i].encoded-f[i].sent;
            if(f[i].encoded-f[i].scheduled>1000./FPS) late++;
        }
    }
    qsort(latency,n,sizeof(double),cmp);
    printf("h264 %dx%d hw_enc=%s frames=%d bytes=%zu elapsed_ms=%.1f encode_p95_ms=%.2f late=%d/%d\n",
        w,h,hardware(enc,KEY(kVTCompressionPropertyKey_UsingHardwareAcceleratedVideoEncoder)),
        COUNT,bytes,elapsed,latency[(95*n+99)/100-1],late,n);
    fflush(stdout);
    VTCompressionSessionInvalidate(enc); CFRelease(enc);
    Callbacks callbacks={decoded,NULL};
    CHECK(VTDecompressionSessionCreate(NULL,CMSampleBufferGetFormatDescription(f[0].sample),
                                       NULL,NULL,&callbacks,&dec));
    start=now();
    for(int i=0;i<COUNT;i++)
        CHECK(VTDecompressionSessionDecodeFrame(dec,f[i].sample,0,&f[i],NULL));
    CHECK(VTDecompressionSessionFinishDelayedFrames(dec));
    CHECK(VTDecompressionSessionWaitForAsynchronousFrames(dec));
    elapsed=now()-start;
    int valid=0;
    for(int i=0;i<COUNT;i++){
        if(f[i].w==(size_t)w && f[i].h==(size_t)h) valid++;
        CFRelease(f[i].sample);
    }
    printf("hw_dec=%s decoded_size_ok=%d/%d decode_fps=%.2f\n",
           hardware(dec,KEY(kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder)),
           valid,COUNT,COUNT*1000./elapsed);
    VTDecompressionSessionInvalidate(dec); CFRelease(dec);
    return valid==COUNT && bytes>0 ? 0 : 6;
}
