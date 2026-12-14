// Measure only the specified process on the Windows default playback endpoint.
// No audio samples, loopback streams, capture endpoints or session names are read.
#include <windows.h>
#include <mmdeviceapi.h>
#include <audiopolicy.h>
#include <endpointvolume.h>
#include <wrl/client.h>
#include <cstdio>
#include <cstdlib>
#include <cerrno>

using Microsoft::WRL::ComPtr;
#define CHECK(hr) do { HRESULT status_ = (hr); if (FAILED(status_)) { \
    std::fprintf(stderr, "Audio API error at line %d: 0x%08lx\n", __LINE__, status_); return 2; \
} } while (0)

static int monitor(DWORD pid) {
    ComPtr<IMMDeviceEnumerator> devices;
    CHECK(CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL,
                           IID_PPV_ARGS(&devices)));
    ComPtr<IMMDevice> playback;
    CHECK(devices->GetDefaultAudioEndpoint(eRender, eMultimedia, &playback));
    ComPtr<IAudioSessionManager2> manager;
    CHECK(playback->Activate(__uuidof(IAudioSessionManager2), CLSCTX_ALL, nullptr,
                             reinterpret_cast<void**>(manager.GetAddressOf())));
    ComPtr<IAudioMeterInformation> meter;
    const ULONGLONG start = GetTickCount64();
    unsigned hits = 0, polls = 0;
    float peak = 0;
    while (GetTickCount64() - start < 12000) {
        if (!meter) {
            ComPtr<IAudioSessionEnumerator> sessions;
            CHECK(manager->GetSessionEnumerator(&sessions));
            int count = 0;
            CHECK(sessions->GetCount(&count));
            for (int i = 0; i < count; ++i) {
                ComPtr<IAudioSessionControl> base;
                ComPtr<IAudioSessionControl2> ctrl;
                DWORD id = 0;
                if (FAILED(sessions->GetSession(i, &base)) || FAILED(base.As(&ctrl)) ||
                    ctrl->GetProcessId(&id) != S_OK || id != pid) continue;
                CHECK(ctrl.As(&meter));
                break;
            }
        }
        if (meter) {
            float level = 0;
            CHECK(meter->GetPeakValue(&level));
            ++polls;
            if (level > 0.0001f) ++hits;
            if (level > peak) peak = level;
        }
        Sleep(meter ? 10 : 50);
    }
    std::printf("polls=%u non_silent=%u peak=%.6f\n", polls, hits, peak);
    return hits ? 0 : 3;
}

int main(int argc, char **argv) {
    if (argc != 2 || argv[1][0] == '-') return 1;
    char *end = nullptr;
    errno = 0;
    const unsigned long pid = std::strtoul(argv[1], &end, 10);
    if (errno || !pid || !end || *end) return 1;
    CHECK(CoInitializeEx(nullptr, COINIT_MULTITHREADED));
    int status = monitor(pid);
    CoUninitialize();
    return status;
}
