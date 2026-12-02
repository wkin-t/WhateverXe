#!/usr/bin/env python3
"""Exercise production clock transaction ownership and balanced native PW1 refs."""
from pathlib import Path
import re,subprocess,tempfile
r=Path(__file__).resolve().parents[1];s=(r/'WhateverXe/kern_xe.cpp').read_text()
state=re.search(r'struct ComboClockTransaction \{.*?\n\}',s,re.S).group()
state+=' comboClockTransaction;\n'+re.search(r'static bool comboClockAccess\(.*?\n\}',s,re.S).group()
functions='\n'.join([
 re.search(r'(?:bool|void) XE::'+n+r'\(.*?\n\}',s,re.S).group()
 for n in ['comboBeginClock','comboEndClock','comboClockTranslateWrite','wrapADLSEnableClocks',
           'adlsInstallAGDCFilter']
] + [
 re.search(r'uint8_t \*XE::adlsAGDCDPFramebuffer\(.*?\n\}',s,re.S).group(),
 re.search(r'uint64_t XE::adlsAGDCFilter\(.*?\n\}',s,re.S).group(),
])
code=r'''
#include "kern_adls_clock.hpp"
#include "kern_dsi_restart.hpp"
#include "kern_dsi_panel.hpp"
#include "kern_display13_fb_memory.hpp"
#include "kern_display13_transcoder.hpp"
#include <cassert>
#include <cstdio>
#include <cstring>
#include <map>
struct IORecursiveLock {unsigned depth=0;};
void IORecursiveLockLock(IORecursiveLock *l){++l->depth;}
void IORecursiveLockUnlock(IORecursiveLock *l){assert(l->depth);--l->depth;}
uintptr_t thread=1;
void *current_thread(){return reinterpret_cast<void *>(thread);}
unsigned refs=0,getCount=0,putCount=0,reads=0;
std::map<unsigned long,uint32_t> mmio;
struct {Display13Transcoder::Bindings transcoders;XELP::DSI::Readout bootDSI;} display13FBPower;
alignas(8) uint8_t ctl[0x1C20]{},port[0x700]{},access[0x80]{},power[0x100]{};
uint32_t config[6]{};
template<class T>T &at(void *p,unsigned off){return *reinterpret_cast<T *>(static_cast<uint8_t *>(p)+off);}
struct IORegistryEntry {
 static IORegistryEntry *getRegistryRoot(){static IORegistryEntry o;return &o;}
 void setProperty(const char *,void *,unsigned){}
 void setProperty(const char *,bool){}
};
template<class... T> void tglTransitionRecord(T...){}
uint32_t readNative(void *a,unsigned long reg){assert(a==access && refs && mmio.count(reg));++reads;return mmio.at(reg);}
void getPG(void *p,uint32_t pg){assert(p==power && pg==1);++refs;++getCount;}
void putPG(void *p,uint32_t pg){assert(p==power && pg==1 && refs);--refs;++putCount;}
bool donorEnableSucceeds=true;
void mockDonorEnableClocks(void *,void *p,void *,uint32_t *);
struct XE {
 bool adlsDisplaySelected=true,display13FramebufferRequested=false,adlsAGDCFilterReady=false;
 bool dsiStopAttempted=false,dsiIRQParked=false,dsiResourcesReady=false;
 AlderLakeS::Wiring adlsWiring;
 alignas(8) uint8_t tglPlatformCopy[0x1C0]{};
 void *adlsAGDCController=nullptr;
 uintptr_t adlsAGDCPolicy=0;
 XELP::DSI::Quiesce::Result dsiStop;XELP::DSI::Panel::Shutdown dsiPanelStop;
 struct {bool sleeping=false,failed=false;XELP::DSI::Restart::State host;} dsiRuntimePower;
 struct Native {
  bool ready=true;bool complete(){return ready;}
  void (*getPG)(void*,uint32_t)=::getPG,(*putPG)(void*,uint32_t)=::putPG;
 } tglTCNativeFunctions;
 uintptr_t orgTGLRegisterRead=reinterpret_cast<uintptr_t>(readNative);
 uintptr_t orgComboEnableClocks=reinterpret_cast<uintptr_t>(mockDonorEnableClocks);
 uintptr_t framebufferClockImage=0x100000;
 static uint32_t wrapTGLRegisterRead(void*,unsigned long);
 static bool adlsClockTarget(void*,void*,void*){return true;}
 static uint8_t *adlsPowerTarget(void *p){return p==power?power:nullptr;}
 static bool comboClockPower(void *p,bool on){if(on)getPG(p,1);else putPG(p,1);return true;}
 static uint32_t comboClockRead(void *a,unsigned long r){return readNative(a,r);}
 static void comboClockWrite(void *,unsigned long r,uint32_t v){mmio[r]=v;}
 static bool comboBeginClock(void*,void*,bool,bool&,void *other=nullptr);
 static void comboEndClock();
 static void comboClockTranslateWrite(void*,unsigned long&,uint32_t&,uintptr_t);
 static void wrapADLSEnableClocks(void*,void*,void*,uint32_t*);
 void adlsInstallAGDCFilter(void*);
 uint8_t *adlsAGDCDPFramebuffer(const void*) const;
 static uint64_t adlsAGDCFilter(void*,void*,uint32_t,uint32_t);
} xe,*callbackXE=&xe;
#define FunctionCast(f,p) reinterpret_cast<decltype(&f)>(p)
STATE
FUNCTIONS
void mockDonorEnableClocks(void *,void *p,void *,uint32_t *) {
 auto cfg=*reinterpret_cast<uint32_t **>(static_cast<uint8_t *>(p)+0x548);
 assert(cfg[0]==4); // PHY D must enter donor on its DDI 4 path
 unsigned long pllReg=0x46018;uint32_t v=donorEnableSucceeds?0xcc000000u:0x0c000000u;
 XE::comboClockTranslateWrite(access,pllReg,v,xe.framebufferClockImage+0x6D000);
 mmio[pllReg]=v;
 if(donorEnableSucceeds) {
  unsigned long muxReg=0x164280;uint32_t mv=0x00000400u;
  XE::comboClockTranslateWrite(access,muxReg,mv,xe.framebufferClockImage+0x6D77E);
  mmio[muxReg]=mv;
  assert(cfg[0]==5); // Restored before donor powers DDI 5
 }
}
int main(){
 IORecursiveLock lock;comboClockTransaction.lock=&lock;
 at<void*>(ctl,0xc40)=access;at<void*>(ctl,0xc8)=power;at<void*>(port,0x548)=config;
 at<void*>(access,0x50)=ctl;at<void*>(power,0x10)=ctl;at<void*>(power,0x78)=access;
 mmio={{0x45404,3},{0x164280,0x01e07420},{0x1642bc,0x30},
       {0x46010,0xcc000000},{0x46014,0},{0x46018,0},{0x46030,0}};
 bool keep=false;
 assert(XE::comboBeginClock(ctl,port,true,keep));
 assert(refs==1 && lock.depth==1 && comboClockAccess(access));
 assert(!comboClockAccess(port) && comboClockTransaction.translation.pll==1);
 assert(comboClockTransaction.allocation.binding[0]==2);
 assert(!XE::comboBeginClock(ctl,port,true,keep));assert(refs==1 && lock.depth==1);
 thread=2;assert(!comboClockAccess(access));thread=1;
 // Partial enable: retain the powered PLL's reservation until native teardown.
 mmio[0x46014]=0x0c000000;XE::comboEndClock();
 assert(!refs && !lock.depth && !comboClockAccess(access));
 assert(XE::comboBeginClock(ctl,port,false,keep) && !keep);
 assert(comboClockTransaction.translation.pll==1);
 mmio[0x46014]=0;XE::comboEndClock();assert(!comboClockTransaction.allocation.binding[0]);
 // A gated port without an owned attempt must not stop its stale selector0.
 assert(XE::comboBeginClock(ctl,port,false,keep) && keep);XE::comboEndClock();
 assert(mmio[0x46010]==0xcc000000);
 // ADL-S PHY D (DDI 5): enable allocates from slots 0..2; disable proactively gates PHY D in
 // DPCLKA_CFGCR1 strictly before donor writes, redirects 0x164280 -> 0x1642BC |= 0x10 without
 // touching PHY A/B/C, and translates slot-2 PLL disable to the allocated PLL.
 config[0]=5;config[2]=1;mmio[0x164280]=0x01000800;mmio[0x1642bc]=0x30;
 donorEnableSucceeds=true;
 XE::wrapADLSEnableClocks(ctl,port,nullptr,nullptr);
 assert(config[0]==5 && !comboClockTransaction.phyDConfig && !refs && !lock.depth);
 assert(mmio[0x46014]==0xcc000000 && mmio[0x1642bc]==0x21 && mmio[0x164280]==0x01000800);
 assert(comboClockTransaction.allocation.binding[3]==2);
 assert(XE::comboBeginClock(ctl,port,false,keep) && !keep);
 // Proactive gate in comboBeginClock: PHY D is already gated BEFORE any donor write,
 // while t.before.mux[1] still records the pre-disable 0x21 state.
 assert(mmio[0x1642bc]==0x31 && comboClockTransaction.before.mux[1]==0x21 && mmio[0x164280]==0x01000800);
 {unsigned long r=0x164280;uint32_t v=0x01000800;
  XE::comboClockTranslateWrite(access,r,v,xe.framebufferClockImage+0x6DCA8);
  assert(r==0x1642bc && v==0x31 && mmio[0x164280]==0x01000800);
  mmio[r]=v;
  r=0x46018;v=0;XE::comboClockTranslateWrite(access,r,v,xe.framebufferClockImage+0x6DCE0);
  assert(r==0x46014);mmio[r]=v;}
 XE::comboEndClock();
 assert(mmio[0x1642bc]==0x31 && mmio[0x164280]==0x01000800 && !comboClockTransaction.allocation.binding[3]);

 // PHY D PLL lock timeout: wrapADLSEnableClocks must restore config[0]=5, clear phyDConfig,
 // keep PHY D GATED (never ungate onto an unlocked PLL), and retain binding[3] for teardown.
 mmio[0x46014]=0;mmio[0x1642bc]=0x30;donorEnableSucceeds=false;
 XE::wrapADLSEnableClocks(ctl,port,nullptr,nullptr);
 assert(config[0]==5 && !comboClockTransaction.phyDConfig && !refs && !lock.depth);
 assert(mmio[0x46014]==0x0c000000 && mmio[0x1642bc]==0x30 && comboClockTransaction.allocation.binding[3]==2);
 assert(XE::comboBeginClock(ctl,port,false,keep) && !keep && comboClockTransaction.translation.pll==1);
 mmio[0x46014]=0;XE::comboEndClock();
 assert(!comboClockTransaction.allocation.binding[3]);

 // Multi-display shared PLL (keepPLL==true): DDI 3 HDMI (PHY B) active on PLL 0 AND DDI 5 DP (PHY D)
 // inherited on PLL 0 -> disabling DDI 5 keeps PLL 0 & PHY B untouched, gates PHY D, clears binding[3],
 // and subsequent re-enable of DDI 5 cleanly allocates PLL 1 without disturbing PHY B.
 mmio[0x164280]=0x01000400; // PHY A/C gated, PHY B (DDI 3 HDMI) ungated on PLL 0
 mmio[0x1642bc]=0x20;       // PHY D ungated on PLL 0, PHY E gated
 mmio[0x46010]=0xcc000000;mmio[0x46014]=0;
 comboClockTransaction.allocation.binding[1]=1;
 comboClockTransaction.allocation.binding[3]=1;
 assert(XE::comboBeginClock(ctl,port,false,keep) && keep);
 assert(mmio[0x1642bc]==0x30 && mmio[0x164280]==0x01000400);
 {unsigned long r=0x164280;uint32_t v=0x01000c00;
  XE::comboClockTranslateWrite(access,r,v,xe.framebufferClockImage+0x6DCA8);
  assert(r==0x1642bc && v==0x30 && mmio[0x164280]==0x01000400);}
 XE::comboEndClock();
 assert(mmio[0x46010]==0xcc000000 && mmio[0x164280]==0x01000400 && mmio[0x1642bc]==0x30);
 assert(comboClockTransaction.allocation.binding[1]==1 && !comboClockTransaction.allocation.binding[3]);
 donorEnableSucceeds=true;
 XE::wrapADLSEnableClocks(ctl,port,nullptr,nullptr);
 assert(mmio[0x46010]==0xcc000000 && mmio[0x46014]==0xcc000000);
 assert(mmio[0x164280]==0x01000400 && mmio[0x1642bc]==0x21);
 assert(comboClockTransaction.allocation.binding[1]==1 && comboClockTransaction.allocation.binding[3]==2);
 // Teardown DDI 5 cleanly before subsequent tests
 assert(XE::comboBeginClock(ctl,port,false,keep) && !keep && comboClockTransaction.translation.pll==1);
 mmio[0x46014]=0;XE::comboEndClock();
 comboClockTransaction.allocation.binding[1]=0;
 assert(!comboClockTransaction.allocation.binding[3]);

 // AGDC filter runtime test (under ASan+UBSan, exercising unaligned fb+0x209/0x21D/0x28D reads).
 {
  static unsigned policyCalls=0;static uint64_t policyAnswer=0;
  auto origPolicy=+[](void *,void *,uint32_t,uint32_t)->uint64_t{++policyCalls;return policyAnswer;};
  xe.adlsAGDCFilterReady=true;xe.adlsAGDCController=nullptr;xe.adlsAGDCPolicy=0;
  xe.adlsWiring={};xe.adlsWiring.valid=true;xe.adlsWiring.hdmi=1U<<3;xe.adlsWiring.dp=1U<<5;
  xe.adlsWiring.pin[3]=9;xe.adlsWiring.pin[5]=11;
  uint32_t c3[]={3,9,2,0,0x800,0x202},c5[]={5,11,1,0,0x400,0x201};
  memcpy(xe.tglPlatformCopy+0x20+24*3,c3,sizeof(c3));
  memcpy(xe.tglPlatformCopy+0x20+24*5,c5,sizeof(c5));
  alignas(8) static uint8_t fbDP[0x4B00]{},fbHDMI[0x4B00]{},pathDP[0x3700]{},pathHDMI[0x3700]{},portDP[0x600]{},portHDMI[0x600]{};
  at<uint32_t*>(portDP,0x548)=reinterpret_cast<uint32_t*>(xe.tglPlatformCopy+0x20+24*5);
  at<uint32_t*>(portHDMI,0x548)=reinterpret_cast<uint32_t*>(xe.tglPlatformCopy+0x20+24*3);
  at<void*>(pathDP,0x3648)=portDP;at<void*>(pathHDMI,0x3648)=portHDMI;
  at<int32_t>(fbDP,0x3FD8)=0;at<uint32_t>(fbDP,0x4A00)=1;at<void*>(fbDP,0x4A08)=pathDP;
  at<int32_t>(fbHDMI,0x3FD8)=0;at<uint32_t>(fbHDMI,0x4A00)=1;at<void*>(fbHDMI,0x4A08)=pathHDMI;
  uint32_t avail=1,flags=5,ov=0;
  memcpy(fbDP+0x209,&avail,4);memcpy(fbDP+0x21D,&flags,4);memcpy(fbDP+0x28D,&ov,4);
  at<uint32_t>(ctl,0xD5C)=2;at<void*>(ctl,0xD60)=fbDP;at<void*>(ctl,0xD68)=fbHDMI;
  at<uintptr_t>(ctl,0x1BF8)=reinterpret_cast<uintptr_t>(origPolicy);
  xe.adlsInstallAGDCFilter(ctl);
  assert(at<uintptr_t>(ctl,0x1BF8)==reinterpret_cast<uintptr_t>(XE::adlsAGDCFilter));
  alignas(8) uint8_t req[0x100]{};
  // Fixed DP Validate (0xA) returns 0 without invoking AGDC policy.
  at<uint32_t>(req,0)=0;policyCalls=0;
  assert(XE::adlsAGDCFilter(nullptr,req,0,AlderLakeS::AGDCTiming::Validate)==0 && policyCalls==0);
  // Fixed DP Select (0xC) refused -> forces selected=0 and returns 1.
  at<uint32_t>(req,0xAC)=99;policyAnswer=0;
  assert(XE::adlsAGDCFilter(nullptr,req,0,AlderLakeS::AGDCTiming::Select)==1 && policyCalls==1 && at<uint32_t>(req,0xAC)==0);
  // Fixed HDMI Validate (0xA) passes through to AGDC policy unchanged.
  at<uint32_t>(req,0)=1;policyAnswer=0x42;policyCalls=0;
  assert(XE::adlsAGDCFilter(nullptr,req,0,AlderLakeS::AGDCTiming::Validate)==0x42 && policyCalls==1);
  // Out-of-range index passes through safely.
  at<uint32_t>(req,0)=2;policyAnswer=0x77;policyCalls=0;
  assert(XE::adlsAGDCFilter(nullptr,req,0,AlderLakeS::AGDCTiming::Select)==0x77 && policyCalls==1);
 }

 config[0]=0;config[2]=0;
 // PW1 not acknowledged: no clock-bank reads or unbalanced refs.
 mmio[0x45404]=0;auto n=reads;
 assert(!XE::comboBeginClock(ctl,port,true,keep));assert(reads==n+1);
 mmio[0x45404]=3;mmio[0x164280]=UINT32_MAX;
 assert(!XE::comboBeginClock(ctl,port,true,keep));
 assert(!refs && !lock.depth && getCount==putCount && !comboClockTransaction.thread);
 // TGL and Display13 must never scan or allocate ADL-S extra PLL banks.
 for(bool d13:{false,true}) {
  xe.adlsDisplaySelected=false;xe.display13FramebufferRequested=d13;
  comboClockTransaction.allocation={};
  mmio={{0x45404,3},{0x164280,0x01000C00},{0x46010,0},{0x46014,0}};
  assert(XE::comboBeginClock(ctl,port,true,keep));
  assert(comboClockTransaction.translation.pll==0);
  XE::comboEndClock();
  assert(!refs && !lock.depth);
 }
 // Production transaction discovers/pins DSI's PLL1 before selecting B's
 // clock, even with both DDI gates closed. No donor call may own DSI PHY A.
 comboClockTransaction.allocation={};config[0]=1;at<uint32_t>(access,0x60)=0x1000000;
 display13FBPower.transcoders.dsi0Pipe=0;
 mmio={{0x45404,0xFC0F},{0x51004,0x40000000},{0x164280,0x1E07C01},{0x46010,0},{0x46014,0xCC000000},
  {0x7B008,0xC0000000},{0x6B400,0x80030006},{0x70008,0},{0x6B030,0x20130300},{0x6B094,1},
  {0x6B404,0},{0x6B034,0},{0x64000,0x80000000},{0x16428C,0x3001FB},{0x164290,0xE84},
  {0x6B000,0x04650437},{0x6B008,0x044F044D},{0x6B00C,0x07D1077F},{0x6B014,0x07A907A7}};
 display13FBPower.bootDSI=XELP::DSI::decodeReadout([&](uint32_t r,uint32_t &v){assert(mmio.count(r));v=mmio.at(r);return true;},38400);
 assert(XE::comboBeginClock(ctl,port,true,keep) && comboClockTransaction.translation.pll==0);
 XE::comboEndClock();assert(!refs && !lock.depth);
 assert(comboClockTransaction.allocation.external[0]==reinterpret_cast<uintptr_t>(ctl));
 assert(!comboClockTransaction.allocation.reset());
 config[0]=0;assert(!XE::comboBeginClock(ctl,port,true,keep) && !XE::comboBeginClock(ctl,port,false,keep));
 alignas(8) uint8_t otherPort[0x700]{};uint32_t otherConfig[6]{1};at<void*>(otherPort,0x548)=otherConfig;
 mmio[0x164280]&=~0x80CU;mmio[0x46010]=0xCC000000;
 assert(!XE::comboBeginClock(ctl,port,true,keep,otherPort)); // sharing also cannot overwrite DSI's target
 assert(comboClockTransaction.allocation.binding[0]==2);
 config[0]=1;mmio[0x16428C]^=0x400;assert(!XE::comboBeginClock(ctl,port,true,keep));
 assert(!refs && !lock.depth && getCount==putCount);
 puts("PASS production common Combo clock scope: balanced power, failed-enable retention, DSI source revalidation and external PLL ownership");
}
'''.replace('STATE',state).replace('FUNCTIONS',functions)
with tempfile.TemporaryDirectory(prefix='adls-clock-runtime-') as d:
 d=Path(d);(d/'test.cpp').write_text(code)
 subprocess.run(['clang++','-std=c++17','-O1','-fsanitize=address,undefined','-I'+str(r/'WhateverXe'),str(d/'test.cpp'),'-o',str(d/'test')],check=True)
 subprocess.run([str(d/'test')],check=True)
