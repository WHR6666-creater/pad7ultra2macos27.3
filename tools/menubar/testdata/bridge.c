// SPDX-License-Identifier: MIT
// Linux-only fixture for argument widths, copied vs borrowed objects and
// failure propagation through the real purego symbol bindings. No devices.
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

typedef uintptr_t ref;
enum { DICT=1, TEXT, NUM, FLAG };
enum { BAT=1, PANEL=2, PARAMS=3, RANGE=4, MODE=5, KEY=100, VAL=200 };
enum { OK, INVALID, NO_ID, FLOAT_V, BAD_DICT, SHORT_STATS, MORE, NO_PROPS, NO_MATCH, NO_BOOL, LONG_STR, NO_MODE };
static int32_t scenario;
static int32_t refs, ios;
static uint32_t index_;
static const char *const names[] = {
    "Manufacturer", "Model", "BatteryInstalled", "ExternalConnected", "IsCharging",
    "CurrentCapacity", "MaxCapacity", "Voltage", "Amperage", "InstantAmperage",
    "Temperature", "CycleCount", "PdContractSent", "PdReqMv", "PdReqMa",
    "jinghu-perf-diag", "IODisplayParameters", "brightness", "value", "min", "max"
};
static const unsigned keycount = sizeof names / sizeof *names;
void fixtureScenario(int32_t n) { scenario=n; }
int32_t fixtureRefs(void) { return refs; }
int32_t fixturePorts(void) { return ios; }

ref CFDictionaryGetTypeID(void) { return DICT; }
ref CFStringGetTypeID(void) { return TEXT; }
ref CFNumberGetTypeID(void) { return NUM; }
ref CFBooleanGetTypeID(void) { return FLAG; }
ref CFGetTypeID(ref x) {
    if (x==BAT && scenario==BAD_DICT) return TEXT;
    if (x>=BAT && x<=RANGE) return DICT;
    if (x==VAL+2 && scenario==NO_BOOL) return NUM;
    if (x>=VAL+2 && x<=VAL+4) return FLAG;
    if (x==VAL || x==VAL+1 || x==VAL+15) return TEXT;
    return NUM;
}
ref CFStringCreateWithCString(ref alloc,const char *str,uint32_t encoding) {
    if (alloc || encoding!=0x08000100u) return 0;
    for (unsigned i=0;i<keycount;i++) if (!strcmp(names[i],str)) {refs++;return KEY+i;}
    return 0;
}
ref CFDictionaryGetValue(ref d,ref key) {
    if (key<KEY || key>=KEY+keycount) return 0;
    ref k=key-KEY;
    if (d==BAT && k<=14) return VAL+k;
    if (d==PANEL && k==15) return VAL+k;
    if (d==PANEL && k==16) return PARAMS;
    if (d==PARAMS && k==17) return RANGE;
    if (d==RANGE && k>=18) return VAL+k;
    return 0;
}
bool CFStringGetCString(ref obj,char *dst,int64_t n,uint32_t enc) {
    const char *s=obj==VAL ? "Xiaomi" : obj==VAL+1 ? "O80_12000mAh" : "j=0 s=0 t=2";
    if (scenario==LONG_STR || n<1 || enc!=0x08000100u || strlen(s)>=(uint64_t)n) return false;
    memcpy(dst,s,strlen(s)+1);
    return true;
}
bool CFNumberIsFloatType(ref obj) { return scenario==FLOAT_V && obj==VAL+7; }
bool CFNumberGetValue(ref obj,int64_t kind,int64_t *out) {
    static const int64_t v[]={0,0,0,0,0,76,100,7700,-600,4294966696LL,3140,21,0,0,0,0,0,0,4096,0,8191};
    if (obj<VAL || obj>=VAL+keycount || kind!=4) return false;
    *out=v[obj-VAL];
    return true;
}
bool CFBooleanGetValue(ref obj) { return obj==VAL+2; }
void CFRelease(ref x) {if (x) refs--;}

ref IOServiceMatching(const char *s) {return strcmp(s,"IOPMPowerSource") ? 0 : BAT;}
ref IOServiceNameMatching(const char *s) {return strcmp(s,"backlight") ? 0 : PANEL;}
int32_t IOServiceGetMatchingServices(uint32_t port,ref q,uint32_t *it) {
    if (scenario==NO_MATCH || port || !q) return -1;
    *it=(uint32_t)q;
    ios++; index_=0;
    return 0;
}
uint32_t IOIteratorNext(uint32_t it) {
    if (index_++ && scenario!=MORE) return 0;
    ios++; return it+10;
}
uint32_t IOIteratorIsValid(uint32_t it) {return it && scenario!=INVALID;}
int32_t IOObjectRelease(uint32_t it) {if (it) ios--;return 0;}
int32_t IORegistryEntryCreateCFProperties(uint32_t svc,ref *out,ref a,uint32_t flags) {
    if (scenario==NO_PROPS || a || flags || svc<11 || svc>12) return -1;
    *out=svc-10;refs++;
    return 0;
}
int32_t IORegistryEntryGetRegistryEntryID(uint32_t svc,uint64_t *id) {
    if (scenario==NO_ID || svc!=11) return -1;
    *id=UINT64_C(0x123456789abcdef0);
    return 0;
}
uint32_t CGMainDisplayID(void) {return 42;}
ref CGDisplayCopyDisplayMode(uint32_t d) {if (d!=42 || scenario==NO_MODE) return 0;refs++;return MODE;}
double CGDisplayModeGetRefreshRate(ref m) {return m==MODE ? 119.88 : 0.0;}
uint32_t mach_host_self(void) {return 123;}
int getpagesize(void) {return 16384;}
int32_t host_statistics(uint32_t host,int32_t flavor,uint32_t *cpu,uint32_t *cnt) {
    if (host!=123 || flavor!=3 || *cnt!=4) return -1;
    cpu[0]=14;cpu[1]=8;cpu[2]=77;cpu[3]=1;
    *cnt=scenario==SHORT_STATS ? 3 : 4;
    return 0;
}
int32_t host_statistics64(uint32_t host,int32_t flavor,uint32_t *vm,uint32_t *cnt) {
    if (host!=123 || flavor!=4 || *cnt<38) return -1;
    vm[1]=65536;vm[3]=32768;vm[32]=16384;
    *cnt=scenario==SHORT_STATS ? 129 : 38;
    return 0;
}
