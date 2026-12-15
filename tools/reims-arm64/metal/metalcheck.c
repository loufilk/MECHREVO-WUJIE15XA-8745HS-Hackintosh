// macOS ARM64 and x86-64 Metal smoke test. No Xcode installation, private API or network.
// Public Objective-C methods dispatched at runtime for cross-building without an SDK.
#include <dlfcn.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/sysctl.h>
#include <time.h>
#include <unistd.h>

typedef void *Obj;
typedef unsigned long U;
typedef struct { U x, y, z; } Grid;
typedef struct { double width, height; } Size;
typedef struct { double x, y, width, height; } Rect;
typedef struct { double r,g,b,a; } Color;
static Obj (*cls)(const char *);
static Obj (*sel)(const char *);
static void (*send)(void);
static void *(*pool_push)(void);
static void (*pool_pop)(void *);
#define M(R,...) ((R(*)(Obj,Obj,##__VA_ARGS__))send)
#define O(a,b) M(Obj)(a,sel(b))
#define V(a,b) M(void)(a,sel(b))
#define N(a,b) M(U)(a,sel(b))
#define D(a,b) M(double)(a,sel(b))
#define PROP(a,b,t,c) M(void,t)(a,sel(b),c)
#define SET(a,b,c) PROP(a,b,Obj,c)
#define NUM(a,b,c) PROP(a,b,U,c)
#define IDX(a) M(Obj,U)(a,sel("objectAtIndexedSubscript:"),0)
static void check(int ok, const char *why) {
    if (!ok) { fprintf(stderr,"FAIL %s\n",why); exit(2); }
}
static void *load(const char *name) {
    void *lib = dlopen(name, RTLD_NOW | RTLD_LOCAL);
    if (!lib) { fprintf(stderr,"Cannot load %s: %s\n",name,dlerror()); exit(2); }
    return lib;
}
static void *symbol(void *lib, const char *name) {
    void *f=dlsym(lib,name);
    check(f!=NULL,name);
    return f;
}
static Obj str(const char *s) {
    return M(Obj,const char *)(cls("NSString"),sel("stringWithUTF8String:"),s);
}
static const char *utf(Obj s) { return s ? M(const char *)(s,sel("UTF8String")) : "(none)"; }
static Obj require(Obj o, Obj err, const char *step) {
    if (!o) { fprintf(stderr,"FAIL %s: %s\n",step,utf(O(err,"localizedDescription"))); exit(2); }
    return o;
}
static double ms(void) { return (double)clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)/1e6; }
static int cmp(const void *a, const void *b) {
    double x=*(const double*)a, y=*(const double*)b;
    return (x>y)-(x<y);
}
static void summary(const char *what, double *a, int count) {
    if (!count) { printf("%s n=0 timing=unavailable\n",what); return; }
    qsort(a,count,sizeof(double),cmp);
    double sum=0;
    for(int i=0;i<count;i++) sum+=a[i];
    printf("%s n=%d mean_ms=%.3f p50_ms=%.3f p95_ms=%.3f max_ms=%.3f\n",
           what,count,sum/count,a[(count-1)/2],a[(95*count+99)/100-1],a[count-1]);
}
static const char *shader =
    "#include <metal_stdlib>\nusing namespace metal;\n"
    "kernel void verify(device uint *out [[buffer(0)]], constant uint &seed [[buffer(1)]],"
    " uint i [[thread_position_in_grid]]) {"
    " uint v=i^seed; for(uint k=0;k<32;k++){ v=(v^(v>>16))*0x7feb352du+k; } out[i]=v; }\n"
    "struct P {float4 pos [[position]]; float3 color;};\n"
    "vertex P vert(uint i [[vertex_id]], constant float &x [[buffer(0)]]) {"
    " float2 v[]={float2(-0.52f,-0.50f),float2(0.52f,-0.50f),float2(0,0.64f)};"
    " P p; p.pos=float4(v[i]+float2(x,0),0,1);"
    " p.color=float3(i==0?1.f:0.1f,i==1?1.f:0.1f,i==2?1.f:0.1f); return p; }\n"
    "fragment float4 frag(P p [[stage_in]]) {return float4(p.color,1.f);}\n";
static Obj fn(Obj lib, const char *name) {
    Obj f=M(Obj,Obj)(lib,sel("newFunctionWithName:"),str(name));
    return require(f,NULL,name);
}
static void finish(Obj cb) {
    V(cb,"commit");
    V(cb,"waitUntilCompleted");
    if (N(cb,"status")!=4) require(NULL,O(cb,"error"),"command buffer");
}
static void compute(Obj dev, Obj queue, Obj lib) {
    enum { COUNT=262144, TRIALS=12 };
    Obj err=NULL;
    double pipe_start=ms();
    Obj pipe=M(Obj,Obj,Obj*)(dev,sel("newComputePipelineStateWithFunction:error:"),
                             fn(lib,"verify"),&err);
    require(pipe,err,"compute pipeline");
    printf("compute_pipeline_ms=%.3f\n",ms()-pipe_start);
    Obj buffer=M(Obj,U,U)(dev,sel("newBufferWithLength:options:"),COUNT*sizeof(uint32_t),0);
    uint32_t *out=O(buffer,"contents");
    check(out!=NULL,"shared buffer");
    double wall[TRIALS], gpu[TRIALS];
    int timed=0;
    for(int j=-2;j<TRIALS;j++) {
        void *p=pool_push();
        uint32_t seed=0x52350000u+(uint32_t)j;
        double start=ms();
        Obj cb=O(queue,"commandBuffer");
        Obj e=O(cb,"computeCommandEncoder");
        SET(e,"setComputePipelineState:",pipe);
        M(void,Obj,U,U)(e,sel("setBuffer:offset:atIndex:"),buffer,0,0);
        M(void,const void*,U,U)(e,sel("setBytes:length:atIndex:"),&seed,sizeof(seed),1);
        M(void,Grid,Grid)(e,sel("dispatchThreadgroups:threadsPerThreadgroup:"),
                          (Grid){COUNT/128,1,1},(Grid){128,1,1});
        V(e,"endEncoding");
        finish(cb);
        double elapsed=ms()-start, a=D(cb,"GPUStartTime"), b=D(cb,"GPUEndTime");
        if(j>=0) {
            wall[j]=elapsed;
            if (b>a && a>0) gpu[timed++]=(b-a)*1000;
        }
        // Validate every output each time with a changing seed. Exclude this from timing.
        for(uint32_t i=0;i<COUNT;i++) {
            uint32_t v=i^seed;
            for(uint32_t k=0;k<32;k++) v=(v^(v>>16))*0x7feb352du+k;
            if(out[i]!=v) { fprintf(stderr,"FAIL trial=%d word=%u got=%u expected=%u\n",j,i,out[i],v);exit(3); }
        }
        pool_pop(p);
    }
    printf("PASS Metal compute: %u uints x %d passes, 32 rounds, 0 mismatches\n",COUNT,TRIALS+2);
    summary("compute_submit_to_complete",wall,TRIALS);
    summary("compute_gpu_timestamps",gpu,timed);
}

static void draw(Obj dev, Obj queue, Obj lib) {
    enum {W=800,H=500,MAX_FRAMES=180};
    load("/System/Library/Frameworks/AppKit.framework/AppKit");
    load("/System/Library/Frameworks/QuartzCore.framework/QuartzCore");
    Obj app=O(cls("NSApplication"),"sharedApplication");
    M(signed char,long)(app,sel("setActivationPolicy:"),0);
    V(app,"finishLaunching");
    Obj win=M(Obj,Rect,U,U,signed char)(O(cls("NSWindow"),"alloc"),
        sel("initWithContentRect:styleMask:backing:defer:"),(Rect){0,0,W,H},1,2,0);
    require(win,NULL,"NSWindow");
    SET(win,"setTitle:",str("ReimsLab | Metal 800 x 500"));
    V(win,"center");
    Obj view=O(win,"contentView");
    Obj layer=O(cls("CAMetalLayer"),"layer");
    require(layer,NULL,"CAMetalLayer");
    SET(layer,"setDevice:",dev);
    NUM(layer,"setPixelFormat:",80);  // BGRA8Unorm
    PROP(layer,"setFrame:",Rect,((Rect){0,0,W,H}));
    PROP(layer,"setDrawableSize:",Size,((Size){W,H}));
    SET(view,"setLayer:",layer);
    PROP(view,"setWantsLayer:",signed char,1);
    SET(win,"makeKeyAndOrderFront:",NULL);
    PROP(app,"activateIgnoringOtherApps:",signed char,1);
    double pipe_start=ms();
    Obj spec=O(cls("MTLRenderPipelineDescriptor"),"new"), err=NULL;
    SET(spec,"setVertexFunction:",fn(lib,"vert"));
    SET(spec,"setFragmentFunction:",fn(lib,"frag"));
    NUM(IDX(O(spec,"colorAttachments")),"setPixelFormat:",80);
    Obj pipe=M(Obj,Obj,Obj*)(dev,sel("newRenderPipelineStateWithDescriptor:error:"),spec,&err);
    require(pipe,err,"render pipeline");
    printf("render_pipeline_ms=%.3f\n",ms()-pipe_start);
    Obj mode=str("kCFRunLoopDefaultMode"), past=O(cls("NSDate"),"distantPast");
    double frame[MAX_FRAMES], delta[MAX_FRAMES],gpu[MAX_FRAMES], prior=0, start=0;
    int n=0, nd=0, ng=0, late=0, presented=0;
    Obj last=NULL;
    printf("draw_begin pixel_width=%u pixel_height=%u\n",W,H);
    for(int i=-5;i<MAX_FRAMES;i++) {
        void *pool=pool_push();
        if(i==0) start=ms();
        double t=ms();
        for (int count=0; count<24; count++) {
            Obj event=M(Obj,U,Obj,Obj,signed char)(app,
                sel("nextEventMatchingMask:untilDate:inMode:dequeue:"),~(U)0,past,mode,1);
            if (!event) break;
            SET(app,"sendEvent:",event);
        }
        V(app,"updateWindows");
        V(cls("CATransaction"),"flush");
        Obj dr=O(layer,"nextDrawable");
        require(dr,NULL,"nextDrawable");
        Obj pass=O(cls("MTLRenderPassDescriptor"),"renderPassDescriptor");
        Obj ca=IDX(O(pass,"colorAttachments"));
        SET(ca,"setTexture:",O(dr,"texture"));
        NUM(ca,"setLoadAction:",2);
        NUM(ca,"setStoreAction:",1);
        PROP(ca,"setClearColor:",Color,((Color){0.03,0.04,0.09,1}));
        Obj cb=O(queue,"commandBuffer");
        Obj enc=M(Obj,Obj)(cb,sel("renderCommandEncoderWithDescriptor:"),pass);
        require(enc,NULL,"render encoder");
        SET(enc,"setRenderPipelineState:",pipe);
        float offset=0.36f*sinf((float)i*0.085f);
        M(void,void*,U,U)(enc,sel("setVertexBytes:length:atIndex:"),&offset,sizeof(offset),0);
        M(void,U,U,U)(enc,sel("drawPrimitives:vertexStart:vertexCount:"),3,0,3);
        V(enc,"endEncoding");
        SET(cb,"presentDrawable:",dr);
        finish(cb);
        double end=ms();
        if (i>=0) {
            frame[n++]=end-t;
            double a=D(cb,"GPUStartTime"), b=D(cb,"GPUEndTime");
            if (a>0 && b>a) gpu[ng++]=(b-a)*1000;
            double stamp=last ? D(last,"presentedTime") : 0;
            if(stamp>0 && stamp>prior) {
                if(prior>0) {
                    delta[nd]=(stamp-prior)*1000;
                    if(delta[nd]>33.34) late++;
                    nd++;
                }
                prior=stamp;
                presented++;
            }
        }
        if(last) V(last,"release");
        last=O(dr,"retain");
        pool_pop(pool);
        if (n>=15 && end-start>12000) break;
    }
    double span=ms()-start;
    if(last) V(last,"release");
    printf("draw_end submit_complete_fps=%.2f wall_ms=%.2f frames=%d presentations_observed=%d gaps_above_33ms=%d\n",
           1000*n/span,span,n,presented,late);
    summary("draw_wall",frame,n);
    summary("draw_gpu_timestamps",gpu,ng);
    summary("drawable_presentation_gaps",delta,nd);
    SET(win,"orderOut:",NULL);
}

int main(int argc, char **argv) {
    if (argc>3 || (argc>=2 && strcmp(argv[1],"compute") && strcmp(argv[1],"draw"))) return 1;
    setvbuf(stdout,NULL,_IONBF,0);
    char vers[96]={0}; size_t sz=sizeof(vers);
    if (!sysctlbyname("kern.osproductversion",vers,&sz,NULL,0)) printf("macOS %s\n",vers);
    void *objc=load("/usr/lib/libobjc.A.dylib");
    cls=symbol(objc,"objc_getClass");
    sel=symbol(objc,"sel_registerName");
    send=symbol(objc,"objc_msgSend");
    pool_push=symbol(objc,"objc_autoreleasePoolPush");
    pool_pop=symbol(objc,"objc_autoreleasePoolPop");
    load("/System/Library/Frameworks/Foundation.framework/Foundation");
    void *metal=load("/System/Library/Frameworks/Metal.framework/Metal");
    Obj (*make)(void)=symbol(metal,"MTLCreateSystemDefaultDevice");
    void *pool=pool_push();
    Obj dev=require(make(),NULL,"default Metal device");
    printf("device=%s unified=%d\n",utf(O(dev,"name")),(int)M(signed char)(dev,sel("hasUnifiedMemory")));
    Obj queue=require(O(dev,"newCommandQueue"),NULL,"queue");
    Obj err=NULL;
    double start=ms();
    Obj lib;
    if(argc==3){
        Obj url=M(Obj,Obj)(cls("NSURL"),sel("fileURLWithPath:"),str(argv[2]));
        require(url,NULL,"library URL");
        lib=M(Obj,Obj,Obj*)(dev,sel("newLibraryWithURL:error:"),url,&err);
    }else{
        lib=M(Obj,Obj,Obj,Obj*)(dev,sel("newLibraryWithSource:options:error:"),str(shader),NULL,&err);
    }
    require(lib,err,"Metal library");
    printf("%s=%.3f\n",argc==3 ? "library_load_ms" : "shader_compile_ms",ms()-start);
    if(argc<2 || strcmp(argv[1],"draw")) compute(dev,queue,lib);
    if(argc<2 || !strcmp(argv[1],"draw")) draw(dev,queue,lib);
    pool_pop(pool);
    return 0;
}
