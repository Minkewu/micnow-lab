// MicNow TX only. CDC ACM GET_LINE_CODING, no claim, reset, or driver changes.
#include <CoreFoundation/CoreFoundation.h>
#include <IOKit/IOCFPlugIn.h>
#include <IOKit/usb/IOUSBLib.h>
#include <stdio.h>

static int prop(io_registry_entry_t obj, CFStringRef name) {
    int n=-1;
    CFTypeRef x=IORegistryEntryCreateCFProperty(obj,name,kCFAllocatorDefault,0);
    if (x && CFGetTypeID(x)==CFNumberGetTypeID()) CFNumberGetValue(x,kCFNumberIntType,&n);
    if (x) CFRelease(x);
    return n;
}
int main(void) {
    io_iterator_t it=0;
    io_service_t svc=0, tx=0;
    int count=0;
    if(IOServiceGetMatchingServices(kIOMainPortDefault,IOServiceMatching("IOUSBHostDevice"),&it)) return 1;
    while ((svc=IOIteratorNext(it))) {
        int pid=prop(svc,CFSTR("idProduct"));
        if(prop(svc,CFSTR("idVendor"))==0x3654 && (pid==0x4d55 || pid==0x4f55)) {
            count++;
            if(pid==0x4d55 && !tx) { tx=svc; continue; }
        }
        IOObjectRelease(svc);
    }
    IOObjectRelease(it);
    if(count!=1 || !tx) return 2;
    if(IORegistryEntryCreateIterator(tx,kIOServicePlane,kIORegistryIterateRecursively,&it)) return 3;
    int acm=0;
    while((svc=IOIteratorNext(it))){
        if(IOObjectConformsTo(svc,"IOUSBHostInterface") &&
           prop(svc,CFSTR("bInterfaceNumber"))==3 && prop(svc,CFSTR("bInterfaceClass"))==2 &&
           prop(svc,CFSTR("bInterfaceSubClass"))==2) acm++;
        IOObjectRelease(svc);
    }
    IOObjectRelease(it);
    if(acm!=1) return 4;
    IOCFPlugInInterface **p=NULL;
    IOUSBDeviceInterface **dev=NULL;
    SInt32 score=0;
    IOReturn e=IOCreatePlugInInterfaceForService(tx,kIOUSBDeviceUserClientTypeID,kIOCFPlugInInterfaceID,&p,&score);
    IOObjectRelease(tx);
    if(e || !p) { printf("interface %08x\n",e); return 5; }
    HRESULT h=(*p)->QueryInterface(p,CFUUIDGetUUIDBytes(kIOUSBDeviceInterfaceID),(LPVOID*)&dev);
    (*p)->Release(p);
    if(h || !dev) return 6;
    UInt8 buf[7]={0};
    IOUSBDevRequest req={.bmRequestType=0xa1,.bRequest=0x21,.wValue=0,.wIndex=3,.wLength=7,.pData=buf};
    e=(*dev)->DeviceRequest(dev,&req);
    (*dev)->Release(dev);
    if(e || req.wLenDone!=7) { printf("read %08x bytes %u\n",e,(unsigned)req.wLenDone);return 7; }
    printf("CDC GET_LINE_CODING %u %u %u %u\n",buf[0]+256u*buf[1]+65536u*buf[2]+16777216u*buf[3],buf[6],buf[5],buf[4]);
    return 0;
}
