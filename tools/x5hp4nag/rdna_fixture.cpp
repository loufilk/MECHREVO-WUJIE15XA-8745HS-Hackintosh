// CPU fixture only. No IOService, PCI config, firmware or physical register access.
#include "amd/rdna3_dcn314_scanout.h"
#include "amd/phx_topology.h"
#include <cassert>
#include <cstdio>
#include <cstdlib>

using namespace rdna3;

int main(int argc, char **argv) {
    assert(argc == 3);
    const auto *gpu = phx_find_topology(0x1002, 0x1900, 0xba, 0x1d05, 0x5008);
    assert(gpu && phx_topology_valid(gpu));
    assert(gpu->cu_active_number == 12 && gpu->num_rb_pipes == 4);

    // The Windows adapter property is only a modelling input. All addresses are synthetic.
    MemoryPlanInput in{};
    in.is_apu = true;
    in.vram_bytes = 512 * kMiB;
    in.bar0_len = 256 * kMiB;
    in.bar0_addr = in.bar0_cfg_addr = 8 * kGiB;
    in.map_cap = in.bar0_len;
    in.console_off = ~0ull;
    in.tmr_reserve = kDefaultTmrReserveBytes;
    in.scanout_reserve = kDefaultDcnScanoutBytes;
    const auto plan = plan_memory_aperture(in);
    assert(plan.ok && plan.has_hi_pool && !plan.is_full_rebar);
    assert(plan.map_len == 256 * kMiB && plan.vram_limit == plan.map_len);
    assert(plan.vis_pool_base == in.scanout_reserve && plan.vis_pool_size == 192 * kMiB);
    assert(plan.hi_pool_base == plan.vis_pool_base + plan.vis_pool_size);
    assert(plan.hi_pool_size == 192 * kMiB);
    assert(plan.hi_pool_base + plan.hi_pool_size + in.tmr_reserve == in.vram_bytes);
    for (auto point : plan.aperture_pts) assert(point < plan.map_len && !(point % kPageTableAlign));

    const auto upstream = Dcn314Scanout::compute_native_timings();
    assert(upstream.v_total == 1648 && upstream.pixel_clock_hz == 537907200);
    for (int i = 1; i <= 2; ++i) {
        const unsigned hz = 60u * i;
        const auto clock = std::strtoull(argv[i], nullptr, 10);
        DisplayTimings t{2560, 48, 32, 80, 2720, 1600, 6, 6, 88, 1700, hz, clock};
        assert(t.h_active + t.h_front_porch + t.h_sync_width + t.h_back_porch == t.h_total);
        assert(t.v_active + t.v_front_porch + t.v_sync_width + t.v_back_porch == t.v_total);
        assert(clock == uint64_t(t.h_total) * t.v_total * hz);
        const auto stride = t.h_active * 4u;
        assert(uint64_t(stride) * t.v_active * 3 < in.scanout_reserve);
        const auto r = Dcn314Scanout::generate_register_image(t, 0, stride);
        assert(r.otg_h_total == 2719 && r.otg_v_total == 1699);
        assert(r.otg_h_sync_start == 2608 && r.otg_h_sync_end == 2640);
        assert(r.otg_v_sync_start == 1606 && r.otg_v_sync_end == 1612);
        assert(r.dcsurf_surface_pitch == 2560);
    }
    std::puts("PASS simulated topology, 512/256 MiB model and BOE modes at 60/120 Hz");
}
