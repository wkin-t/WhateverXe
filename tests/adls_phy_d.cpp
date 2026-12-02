#include "kern_alderlake_s.hpp"
#include "kern_xelp_combo_clock.hpp"
#include "kern_xelp_probe.hpp"
#include <cassert>
#include <cstdio>
#include <cstring>
#include <vector>

using namespace XELPComboClock;

static ClockSnapshot idle() {
    ClockSnapshot s;
    s.layout = Layout::ADLS;
    s.mux[0] = 0x01000C00; // PHY A/B/C gated
    s.mux[1] = 0x30;       // PHY D/E gated
    return s;
}

int main() {
    // 1. Official Compat 0.8.1 ABI preservation: DisplayDonorCapacity stays 3 slots (0x19),
    //    while AlderLakeS extends ComboBackendMask to 0x39 (DDI 5 DP only) and keeps ComboHDMIMask 0x19.
    {
        static_assert(XELP::DisplayDonorCapacity::comboSlots(XELP::Donor::C004FC1A) == 3,
                      "Preserve official signed AppleIntelTGLCompat 0.8.1 3-slot ABI");
        static_assert(XELP::ADLSComboBackend::mask(XELP::Donor::C004FC1A) == 0x19,
                      "Preserve official Compat 0.8.1 0x19 ProbeConfig capacity");
        static_assert(AlderLakeS::ComboHDMIMask == 0x19, "HDMI on PHY D remains excluded");
        static_assert(AlderLakeS::ComboBackendMask == 0x39, "ADL-S admits DDI 0/3/4/5");

        uint32_t slot = 0;
        assert(AlderLakeS::clockSlot(XELP::Donor::C004FC1A, 0, slot) && slot == 0);
        assert(AlderLakeS::clockSlot(XELP::Donor::C004FC1A, 3, slot) && slot == 1);
        assert(AlderLakeS::clockSlot(XELP::Donor::C004FC1A, 4, slot) && slot == 2);
        assert(AlderLakeS::clockSlot(XELP::Donor::C004FC1A, 5, slot) && slot == 3);
        assert(!AlderLakeS::clockSlot(XELP::Donor::C004FC1A, 6, slot) && slot == ~0U);
        assert(!AlderLakeS::clockSlot(XELP::Donor::Unknown, 5, slot) && slot == ~0U);

        // Compat ProbeConfig stays valid when DDI 5 is present alongside 0x19 routes.
        const auto profile = XELP::identify(0x46808086, 0x0C);
        XELP::ProbeConfig cfg;
        cfg.profile = profile;
        cfg.combo = AlderLakeS::compatProbeCombo(profile.donor, 0x39);
        cfg.comboBackend = XELP::ADLSComboBackend::mask(profile.donor);
        assert(cfg.combo == 0x19 && cfg.comboBackend == 0x19 && cfg.valid());

        // Passing unmasked 0x39 to official Compat 0.8.1 must still be rejected by ProbeConfig::valid().
        XELP::ProbeConfig bad = cfg;
        bad.combo = 0x39;
        assert(!bad.valid());
        bad.combo = 0x19;
        bad.comboBackend = 0x39;
        assert(!bad.valid());
    }

    // 2. Desktop ADL-S VBT routing (DDI 0 DP, DDI 3 HDMI ddc=2, DDI 4 HDMI ddc=3, DDI 5 DP aux=0x30)
    //    plus DDI 5 probe supplement and Combo PHY D register table population.
    {
        XELP::VBT::Ports fw;
        fw.status = XELP::VBT::Status::Valid;
        fw.present = (1U << 0) | (1U << 3) | (1U << 4) | (1U << 5);
        fw.port[0] = {0x60D6, 10, 1, 0x40, 0xC0, 0}; // DPA DP
        fw.port[3] = {0x60D2, 7, 2, 0x00, 0xC0, 0};  // TC1 / PHY B HDMI (GMBUS 9)
        fw.port[4] = {0x60D2, 8, 3, 0x00, 0xC0, 0};  // TC2 / PHY C HDMI (GMBUS 10)
        fw.port[5] = {0x60D6, 9, 4, 0x30, 0xC0, 0};  // TC3 / PHY D DP (AUX 0x30)

        const auto w = AlderLakeS::Wiring::fromFirmware(fw);
        assert(w.valid && w.hdmi == 0x18 && w.dp == 0x21 && w.selected() == 0x39 && w.excluded == 0);
        assert(w.pin[0] == 1 && w.pin[3] == 9 && w.pin[4] == 10 && w.pin[5] == 11);

        alignas(8) uint8_t platform[0x1C0] {};
        platform[0x12] = 9;
        for (unsigned d = 0; d < 9; ++d) {
            const uint32_t rec[] = {d, d >= 3 ? d + 6 : d + 1, 1, d >= 3 ? 1U : 0U, 0x400, 0x201};
            memcpy(platform + 0x20 + 24 * d, rec, sizeof(rec));
        }
        assert(w.apply(platform, sizeof(platform)));

        auto c3 = reinterpret_cast<const uint32_t *>(platform + 0x20 + 24 * 3);
        auto c5 = reinterpret_cast<const uint32_t *>(platform + 0x20 + 24 * 5);
        assert(w.bound(platform, c3) && !w.boundDP(platform, c3));
        assert(w.bound(platform, c5) && w.boundDP(platform, c5));

        // Probe supplement: DDI 5 returns mode 1 only when bound, wiring applied, Compat present, owner matched, and Compat bound (when 0x19 present).
        assert(AlderLakeS::supplementProbeMode(true, true, true, true, XELP::Donor::C004FC1A, w, platform, c5, true) == 1);
        assert(AlderLakeS::supplementProbeMode(true, false, true, true, XELP::Donor::C004FC1A, w, platform, c5, true) == 0);
        assert(AlderLakeS::supplementProbeMode(true, true, false, true, XELP::Donor::C004FC1A, w, platform, c5, true) == 0);
        assert(AlderLakeS::supplementProbeMode(true, true, true, false, XELP::Donor::C004FC1A, w, platform, c5, true) == 0);
        assert(AlderLakeS::supplementProbeMode(true, true, true, true, XELP::Donor::C004FC1A, w, platform, c5, false) == 0);
        assert(AlderLakeS::supplementProbeMode(false, true, true, true, XELP::Donor::C004FC1A, w, platform, c5, true) == 0);
        assert(AlderLakeS::supplementProbeMode(true, true, true, true, XELP::Donor::C004FC1A, w, platform, c3, true) == 0);

        // DDI 5-only board (no 0x19 ports): Compat cannot bind combo==0, supplement admits bound DDI 5 DP
        // ONLY when wiring is applied and Compat provider is loaded.
        XELP::VBT::Ports dpOnly;
        dpOnly.status = XELP::VBT::Status::Valid;
        dpOnly.present = 1U << 5;
        dpOnly.port[5] = {0x60D6, 9, 4, 0x30, 0xC0, 0};
        const auto w5 = AlderLakeS::Wiring::fromFirmware(dpOnly);
        assert(w5.valid && w5.selected() == 0x20 && AlderLakeS::compatProbeCombo(XELP::Donor::C004FC1A, w5.selected()) == 0);
        assert(AlderLakeS::supplementProbeMode(true, true, true, false, XELP::Donor::C004FC1A, w5, platform, c5, true) == 1);
        assert(AlderLakeS::supplementProbeMode(true, false, true, false, XELP::Donor::C004FC1A, w5, platform, c5, true) == 0);
        assert(AlderLakeS::supplementProbeMode(true, true, false, false, XELP::Donor::C004FC1A, w5, platform, c5, true) == 0);
        assert(AlderLakeS::supplementProbeMode(true, true, true, false, XELP::Donor::C004FC1A, w5, platform, c5, false) == 0);

        // Combo PHY D register table population (DDI 5 -> PHY D base 0x161000, MISC 0x64C0C).
        uint32_t regs[0x128 / 4] {};
        regs[4] = 0x64500;
        regs[(0x64C - 0x580) / 4] = 0x46114;
        assert(AlderLakeS::comboRegisters(5, regs, sizeof(regs) / 4));
        assert(regs[(0x5AC - 0x580) / 4] == 0x64C0C);
        assert(regs[(0x5B8 - 0x580) / 4] == 0x16110C);
        assert(regs[(0x648 - 0x580) / 4] == 0x161324);

        // Combo wake/startup enumeration: slot 1 -> DDI 3, slot 2 -> DDI 4 & DDI 5 (PHY D).
        uint32_t mapped[2] {};
        assert(AlderLakeS::comboEnableDDIs(0, mapped) == 0);
        assert(AlderLakeS::comboEnableDDIs(1, mapped) == 1 && mapped[0] == 3);
        assert(AlderLakeS::comboEnableDDIs(2, mapped) == 2 && mapped[0] == 4 && mapped[1] == 5);
        assert(AlderLakeS::comboEnableDDIs(3, mapped) == 0 && AlderLakeS::comboEnableDDIs(5, mapped) == 0);

        // TC1 fixed HDMI (DDI 3) and TC3 fixed DP (DDI 5) both keep Combo mode 1 on legacy HPD.
        assert(w.hotplugMode(true, c3, platform, 0x200, 0x200, 4) == 1);
        assert(w.hotplugMode(true, c5, platform, 0x200, 0x200, 4) == 1);
        assert(w.hotplugMode(false, c3, platform, 0x200, 0x200, 4) == 4);
        assert(w.hotplugMode(true, c3, platform, 0x201, 0x200, 4) == 4);
    }

    // 3. PHY D DPCLKA_CFGCR1 (0x1642BC): select and ungate are separate writes, preserving PHY E.
    //    Also matches real hardware 0x30 -> 0x31 -> 0x21 (PLL 1, PHY E gated).
    {
        uint32_t value = 0x3B;
        std::vector<uint32_t> writes;
        auto read = [&](uint32_t r) { assert(r == PhyDClock::reg); return value; };
        auto write = [&](uint32_t r, uint32_t v) { assert(r == PhyDClock::reg); writes.push_back(v); value = v; };
        PhyDClock::enable(read, write, 1);
        assert((writes == std::vector<uint32_t>{0x39, 0x29}));
        PhyDClock::disable(read, write);
        assert(writes.size() == 3 && writes[2] == 0x39);

        value = 0x30;
        writes.clear();
        PhyDClock::enable(read, write, 1);
        assert((writes == std::vector<uint32_t>{0x31, 0x21}));
    }

    // 4. PHY D allocates only from the three donor PLL slots (0..2), never PLL 3.
    {
        ClockAllocation a;
        auto s = idle();
        auto c = a.choose(Port(3), s, true);
        assert(c.valid && c.pll == 0 && !c.keepPLL);
        s.enable[0] = 0xCC000000U;
        c = a.choose(Port(3), s, true);
        assert(c.valid && c.pll == 1);
        s.enable[1] = s.enable[2] = 0xCC000000U;
        assert(!a.choose(Port(3), s, true).valid);
        assert(!a.choose(Port(4), idle(), true).valid);
    }

    // 5. A bound PHY D reserves its PLL against other PHYs; active PHY D reads CFGCR1 select;
    //    external owner blocks PHY D; non-ADLS layouts reject PHY D.
    {
        ClockAllocation a;
        a.binding[3] = 1;
        auto c = a.choose(Port(0), idle(), true);
        assert(c.valid && c.pll == 1);

        ClockAllocation b;
        auto s = idle();
        s.mux[1] = 0x22; // PHY D ungated on PLL 2, PHY E gated
        c = b.choose(Port(3), s, true);
        assert(c.valid && c.pll == 2);
        b.external[3] = 1;
        assert(!b.choose(Port(3), idle(), true).valid);

        ClockAllocation tgl;
        auto st = idle();
        st.layout = Layout::TGL;
        assert(!tgl.choose(Port(3), st, true).valid);
    }

    // 6. Enable translation & HARDENED disable translation:
    //    - Enable maps slot-2 PLL regs (0x46018/0x164294/0x164298) to chosen PLL, keeps PHY C mux untouched.
    //    - Disable redirects 0x164280 -> 0x1642BC |= 0x10 strictly BEFORE PLL disable, NEVER touching 0x164280!
    {
        const ClockTranslation en{3, 1, true};
        const uint32_t enPC = 0x6D000;
        assert(en.reg(0x46018, enPC) == 0x46014);
        assert(en.reg(0x164294, enPC) == 0x16428C);
        assert(en.reg(0x164298, enPC) == 0x164290);
        assert(en.reg(0x46018, 0x1000) == 0x46018);
        assert(en.mux(0x1234, 0x6D77E) == 0x1234);

        const ClockTranslation dis{3, 1, false};
        const uint32_t disPC = 0x6DCA8;
        unsigned long r = 0x164280;
        uint32_t v = 0x01000800; // donor attempting to gate PHY C in CFGCR0
        uint32_t cfgcr1 = 0x21;  // PHY D ungated on PLL 1, PHY E gated
        auto readCfg = [&](uint32_t reg) { assert(reg == PhyDClock::reg); return cfgcr1; };
        assert(dis.redirectDisableMux(r, v, disPC, readCfg));
        assert(r == 0x1642BC && v == 0x31); // PHY D gated in CFGCR1, PHY E & select preserved, 0x164280 untouched!
        assert(dis.reg(0x46018, disPC) == 0x46014);

        // Must NOT redirect when enabling, for PHY A/B/C, for non-mux regs, or outside disable PC window.
        r = 0x164280; v = 0x1234;
        assert(!en.redirectDisableMux(r, v, enPC, readCfg) && r == 0x164280 && v == 0x1234);
        assert(!dis.redirectDisableMux(r, v, 0x1000, readCfg) && r == 0x164280 && v == 0x1234);
        const ClockTranslation disC{2, 2, false};
        assert(!disC.redirectDisableMux(r, v, disPC, readCfg) && r == 0x164280 && v == 0x1234);
        r = 0x46018;
        assert(!dis.redirectDisableMux(r, v, disPC, readCfg) && r == 0x46018);
    }

    // 7. AGDC timing refusals (f62504a).
    {
        using T = AlderLakeS::AGDCTiming;
        assert(T::refused(0x100, 0, 1));
        assert(T::refused(1, 1, 1));
        assert(T::refused(1, 0xFFFFFFFFU, 1));
        assert(!T::refused(1, 0, 1));
        assert(T::nativeAvailable(1, 5, 0));
        assert(!T::nativeAvailable(0, 5, 0));
        assert(!T::nativeAvailable(1, 2, 0));
        assert(!T::nativeAvailable(1, 5, 1));
    }

    // 8. ADL-S/RPL-S RGB color mode enforcement (a461fc6).
    {
        bool forced = false;
        assert(AlderLakeS::colorMode(true, false, 0x100, forced) == 1 && forced);
        assert(AlderLakeS::colorMode(true, false, 0x200, forced) == 1 && forced);
        assert(AlderLakeS::colorMode(true, false, 1, forced) == 1 && !forced);
        assert(AlderLakeS::colorMode(true, true, 0x100, forced) == 0x100 && !forced);
        assert(AlderLakeS::colorMode(false, false, 0x100, forced) == 0x100 && !forced);
    }

    puts("PASS ADL-S PHY D (Compat 0.8.1 0x19 bridge, VBT routing, clock enable/hardened disable, AGDC, HPD, RGB)");
}
