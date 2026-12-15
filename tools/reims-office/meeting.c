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
API(U,CVPixelBufferGetPixelFormatType,Ref);
API(size_t,CVPixelBufferGetPlaneCount,Ref);
API(Ref,CMSampleBufferGetFormatDescription,Ref);
API(size_t,CMSampleBufferGetTotalSampleSize,Ref);
API(Time,CMSampleBufferGetPresentationTimeStamp,Ref);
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
    GET(CVPixelBufferGetPixelFormatType); GET(CVPixelBufferGetPlaneCount);
    GET(CMSampleBufferGetFormatDescription); GET(CMSampleBufferGetTotalSampleSize);
    GET(CMSampleBufferGetPresentationTimeStamp);
    GET(VTCompressionSessionCreate); GET(VTCompressionSessionEncodeFrame);
    GET(VTCompressionSessionCompleteFrames); GET(VTCompressionSessionInvalidate);
    GET(VTSessionSetProperty); GET(VTSessionCopyProperty); GET(VTDecompressionSessionCreate);
    GET(VTDecompressionSessionDecodeFrame); GET(VTDecompressionSessionFinishDelayedFrames);
    GET(VTDecompressionSessionWaitForAsynchronousFrames); GET(VTDecompressionSessionInvalidate);
}
enum { FPS=30, SHORT=180, LONG_RUN=1800, WARMUP=30 };
typedef struct {
    Ref sample;
    double scheduled, sent, encoded;
    size_t w,h;
    int index, check_pixels, matches, max_error, observed, refs, pts_error;
    U format;
} Frame;
// A moving eight-bit frame counter, two neutral references and two chroma
// references. Sample the centres to avoid compression noise on tile edges.
enum { TILES=12, SIDE=64, TOP=32, LEFT=64, TOLERANCE=20 };
static int level(int i,int tile,int plane){
    if(plane && tile>=10) return (plane==1)==(tile==10) ? 80 : 176;
    if(plane || tile>=10) return 128;
    if(tile>=8) return tile==8 ? 48 : 208;
    return (i>>tile)&1 ? 208 : 48;
}
static void check_pixels(Frame *slot,Ref image){
    slot->format=CVPixelBufferGetPixelFormatType(image);
    if(slot->format!=0x34323076 || CVPixelBufferGetPlaneCount(image)!=2 ||
       slot->w<LEFT+TILES*SIDE || slot->h<TOP+SIDE || CVPixelBufferLockBaseAddress(image,1)) return;
    const uint8_t *luma=CVPixelBufferGetBaseAddressOfPlane(image,0);
    const uint8_t *uv=CVPixelBufferGetBaseAddressOfPlane(image,1);
    size_t dy=CVPixelBufferGetBytesPerRowOfPlane(image,0),duv=CVPixelBufferGetBytesPerRowOfPlane(image,1);
    if(luma && uv && dy>=slot->w && duv>=slot->w){
        for(int k=0;k<TILES;k++){
            int x=LEFT+k*SIDE+SIDE/2,y=TOP+SIDE/2;
            int v[]={luma[y*dy+x],uv[(y/2)*duv+x],uv[(y/2)*duv+x+1]};
            if(k<8 && v[0]>=128) slot->observed|=1<<k;
            for(int j=0;j<3;j++){
                int err=abs(v[j]-level(slot->index,k,j));
                if(err>slot->max_error) slot->max_error=err;
                if(err<=TOLERANCE) slot->matches++;
                else if(j!=0 || k>=8) slot->refs++;
            }
        }
    }
    if(CVPixelBufferUnlockBaseAddress(image,1)) slot->matches=0;
}
static double now(void){ return clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)/1e6; }
static void encoded(Ref context,Ref source,Status rc,U flags,Ref sample){
    (void)context;
    Frame *slot=source;
    if(slot && !rc && !(flags&2) && sample){
        slot->encoded=now();
        slot->sample=CFRetain(sample);
    }
}
static int wrong_pts(Time pts,int i){
    return !(pts.flags&1) || pts.scale<=0 || pts.epoch!=0 ||
           pts.value*(__int128)FPS!=i*(int64_t)pts.scale;
}
static void decoded(Ref context,Ref source,Status rc,U flags,Ref image,Time pts,Time dur){
    (void)context; (void)dur;
    Frame *slot=source;
    if(slot && !rc && !(flags&2) && image){
        slot->w=CVPixelBufferGetWidth(image);
        slot->h=CVPixelBufferGetHeight(image);
        if(slot->check_pixels){
            slot->pts_error=wrong_pts(pts,slot->index);
            check_pixels(slot,image);
        }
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
static Ref scene(int w,int h,int i,int pixels){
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
    if(pixels){
        for(int k=0;k<TILES;k++){
            int left=LEFT+SIDE*k;
            for(int r=TOP;r<TOP+SIDE;r++) memset(y+r*dy+left,level(i,k,0),SIDE);
            for(int r=TOP/2;r<(TOP+SIDE)/2;r++){
                for(int x=left;x<left+SIDE;x+=2){
                    uv[r*duv+x]=level(i,k,1);
                    uv[r*duv+x+1]=level(i,k,2);
                }
            }
        }
    }
    CHECK(CVPixelBufferUnlockBaseAddress(p,0));
    return p;
}
static int cmp(const void *a,const void *b){
    double aa=*(const double *)a,bb=*(const double *)b;
    return (aa>bb)-(aa<bb);
}
static Ref dictionary(Ref key, Ref val){
    Ref d=CFDictionaryCreate(NULL,&key,&val,1,sym("kCFTypeDictionaryKeyCallBacks"),
                             sym("kCFTypeDictionaryValueCallBacks"));
    if(!d) exit(7);
    return d;
}
static int playback(Frame *f, int w, int h, int pixels, int software, int count){
    Ref dec=NULL,spec=NULL,attrs=NULL;
    if(software){
        spec=dictionary(KEY(kVTVideoDecoderSpecification_EnableHardwareAcceleratedVideoDecoder),
                        KEY(kCFBooleanFalse));
        int32_t fmt=0x34323076;
        Ref format=CFNumberCreate(NULL,3,&fmt);
        attrs=dictionary(KEY(kCVPixelBufferPixelFormatTypeKey),format);
        CFRelease(format);
    }
    Callbacks callbacks={decoded,NULL};
    CHECK(VTDecompressionSessionCreate(NULL,CMSampleBufferGetFormatDescription(f[0].sample),
                                       spec,attrs,&callbacks,&dec));
    if(spec) CFRelease(spec);
    if(attrs) CFRelease(attrs);
    double start=now();
    for(int i=0;i<count;i++){
        f[i].matches=f[i].max_error=f[i].observed=f[i].refs=f[i].pts_error=0;
        f[i].w=f[i].h=f[i].format=0;
        CHECK(VTDecompressionSessionDecodeFrame(dec,f[i].sample,0,&f[i],NULL));
    }
    CHECK(VTDecompressionSessionFinishDelayedFrames(dec));
    CHECK(VTDecompressionSessionWaitForAsynchronousFrames(dec));
    double elapsed=now()-start;
    int valid=0,matched=0,max_error=0,bad_pts=0,bad_refs=0,repeat=0,reported=0;
    for(int i=0;i<count;i++){
        if(f[i].w==(size_t)w && f[i].h==(size_t)h) valid++;
        if(f[i].matches==TILES*3) matched++;
        if(f[i].max_error>max_error) max_error=f[i].max_error;
        if(!pixels) continue;
        if(f[i].refs) bad_refs++;
        if(f[i].pts_error || wrong_pts(CMSampleBufferGetPresentationTimeStamp(f[i].sample),i)) bad_pts++;
        if(i && f[i-1].observed==f[i].observed) repeat++;
        if(f[i].matches!=TILES*3 && reported++<6){
            printf("bad frame=%d seen=%d ref_errors=%d bytes=%zu delay_ms=%.1f\n",i,
                   f[i].observed,f[i].refs,CMSampleBufferGetTotalSampleSize(f[i].sample),
                   f[i].encoded-f[i].sent);
        }
    }
    const char *hw_dec=hardware(dec,KEY(kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder));
    printf("hw_dec=%s decoded_size_ok=%d/%d decode_fps=%.2f\n",hw_dec,valid,count,count*1000./elapsed);
    if(pixels){
        printf("format=%08x checked_frames=%d/%d YCbCr_max_error=%d tolerance=%d\n",
               f[0].format,matched,count,max_error,TOLERANCE);
        printf("timestamp_errors=%d reference_errors=%d repeated=%d\n",bad_pts,bad_refs,repeat);
    }
    VTDecompressionSessionInvalidate(dec); CFRelease(dec);
    // An optional second decoder may decline to report its backend. Its pixel and
    // timestamp checks still apply. Require the primary hardware report explicitly.
    if(pixels && (matched!=count || bad_pts || repeat || bad_refs ||
                  (software ? !strcmp(hw_dec,"yes") : strcmp(hw_dec,"yes")))) return 10;
    return valid==count ? 0 : 6;
}
int main(int argc,char **argv){
    if((argc!=2 && argc!=3) || (strcmp(argv[1],"720") && strcmp(argv[1],"1080"))) return 1;
    const char *mode=argc==3 ? argv[2] : "auto";
    int burst=!strcmp(mode,"burst"), split=!strcmp(mode,"split");
    int sustained=!strcmp(mode,"sustain") || !strcmp(mode,"sustain-serial");
    int count=sustained ? LONG_RUN : SHORT;
    int pixels=!strcmp(mode,"verify") || burst || split || !strcmp(mode,"serial") || sustained;
    int required=pixels || !strcmp(mode,"hardware"), bounded=!strcmp(mode,"bounded");
    int drain=!strcmp(mode,"drain") || !strcmp(mode,"serial") || !strcmp(mode,"sustain-serial");
    if(!required && !bounded && !drain && strcmp(mode,"auto")) return 1;
    int h=atoi(argv[1]), w=h*16/9;
    init();
    Ref enc=NULL;
    Frame *f=calloc((size_t)count,sizeof(*f));
    if(!f) return 11;
    printf("mode=%s height=%d\n",mode,h);
    Ref spec=NULL;
    if(required){
        Ref key=KEY(kVTVideoEncoderSpecification_RequireHardwareAcceleratedVideoEncoder);
        Ref yes=KEY(kCFBooleanTrue);
        spec=dictionary(key,yes);
    }
    Status created=VTCompressionSessionCreate(NULL,w,h,0x61766331,spec,NULL,NULL,encoded,NULL,&enc);
    if(spec) CFRelease(spec);
    if(created){ printf("create_status=%d\n",created); free(f); return 8; }
    CHECK(VTSessionSetProperty(enc,KEY(kVTCompressionPropertyKey_RealTime),KEY(kCFBooleanTrue)));
    CHECK(VTSessionSetProperty(enc,KEY(kVTCompressionPropertyKey_AllowFrameReordering),KEY(kCFBooleanFalse)));
    number(enc,KEY(kVTCompressionPropertyKey_ExpectedFrameRate),FPS);
    number(enc,KEY(kVTCompressionPropertyKey_AverageBitRate),h==720 ? 2500000 : 4500000);
    number(enc,KEY(kVTCompressionPropertyKey_MaxKeyFrameInterval),60);
    if(bounded) number(enc,KEY(kVTCompressionPropertyKey_MaxFrameDelayCount),0);
    double start=now();
    for(int i=0;i<count;i++){
        f[i].scheduled=start+1000.*i/FPS;
        double left=f[i].scheduled-now();
        if(!burst && left>0) usleep((unsigned)(left*1000));
        f[i].index=i; f[i].check_pixels=pixels;
        Ref p=scene(w,h,i,pixels);
        f[i].sent=now();
        if(burst) f[i].scheduled=f[i].sent;
        CHECK(VTCompressionSessionEncodeFrame(enc,p,(Time){i,FPS,1,0},(Time){1,FPS,1,0},NULL,&f[i],NULL));
        CFRelease(p);
        if(drain) CHECK(VTCompressionSessionCompleteFrames(enc,(Time){i,FPS,1,0}));
    }
    CHECK(VTCompressionSessionCompleteFrames(enc,(Time){0}));
    double elapsed=now()-start, latency[LONG_RUN];
    int n=0,late=0;
    size_t bytes=0;
    for(int i=0;i<count;i++){
        if(!f[i].sample){ fprintf(stderr,"missing encoded frame %d\n",i); return 5; }
        bytes+=CMSampleBufferGetTotalSampleSize(f[i].sample);
        if(i>=WARMUP){
            latency[n++]=f[i].encoded-f[i].sent;
            if(f[i].encoded-f[i].scheduled>1000./FPS) late++;
        }
    }
    qsort(latency,n,sizeof(double),cmp);
    const char *hw_enc=hardware(enc,KEY(kVTCompressionPropertyKey_UsingHardwareAcceleratedVideoEncoder));
    printf("h264 %dx%d hw_enc=%s frames=%d bytes=%zu elapsed_ms=%.1f encode_p95_ms=%.2f late=%d/%d\n",
        w,h,hw_enc,
        count,bytes,elapsed,latency[(95*n+99)/100-1],late,n);
    if(sustained){
        printf("encode_p50_ms=%.2f encode_p99_ms=%.2f worst_ms=%.2f\n",
               latency[(50*n+99)/100-1],latency[(99*n+99)/100-1],latency[n-1]);
        if(getenv("CHECK_TIMINGS") && !strcmp(getenv("CHECK_TIMINGS"),"1")){
            for(int i=0;i<count;i++)
                printf("timing %d %.3f %.3f %.3f\n",i,f[i].scheduled-start,f[i].sent-start,f[i].encoded-start);
        }
    }
    fflush(stdout);
    VTCompressionSessionInvalidate(enc); CFRelease(enc);
    int rc=playback(f,w,h,pixels,0,count);
    if(burst || split || (pixels && rc)){
        puts("same stream, software decode requested");
        int other=playback(f,w,h,pixels,1,count);
        if(!rc) rc=other;
    }
    for(int i=0;i<count;i++) CFRelease(f[i].sample);
    free(f);
    if(required && strcmp(hw_enc,"yes")) return 9;
    return bytes ? rc : 6;
}
