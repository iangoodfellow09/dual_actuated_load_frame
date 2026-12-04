// Production ADC producer/consumer: direct reserved-slot writes at 500 Hz.
#include <Arduino.h>
#include <cassert>
#include <iostream>
#include "Acquisition.h"
#include "Controller.h"

volatile uint8_t DIDR0=0,ADMUX=0,ADCSRB=0,ADCSRA=0,TCCR5A=0,TCCR5B=0,TIMSK5=0,TIFR5=0;
volatile uint16_t TCNT5=0,OCR5A=0,ADC=0;
void pinMode(uint8_t,uint8_t){}
namespace loadframe {
ControllerCore controllerCore;
uint64_t now=1000;
uint64_t deviceTimeUs(){return now;}
uint64_t deviceTimeUsFromISR(){return now;}
void acquisitionTimerInterrupt();
void acquisitionAdcInterrupt();
}
using namespace loadframe;
ErrorCode command(uint8_t op,bool rate=false){
    uint8_t bytes[16]={},response[178]={};Writer w(bytes,sizeof(bytes)),reply(response,sizeof(response));
    if(rate){w.u16(500);w.f32(5);}
    Reader r(bytes,w.length);return controllerCore.command(op,r,reply,now);
}
void complete(uint16_t a,uint16_t b){ADC=a;acquisitionAdcInterrupt();ADC=b;acquisitionAdcInterrupt();}
int main(){
    initializeAcquisition();assert(command(SET_ACQUISITION,true)==NO_ERROR);
    assert(command(ACQ_START)==NO_ERROR);serviceAcquisition();assert(OCR5A==499);
    for(uint32_t seq=1;seq<=30;++seq){
        now=seq*1000;acquisitionTimerInterrupt();
        RawScan scan;assert(!popAcquisitionScan(scan)); // incomplete scans stay private
        complete(100+seq,200+seq);assert(popAcquisitionScan(scan));
        assert(scan.sequence==seq&&scan.timeUs==now);
        assert(scan.raw[0]==100+seq&&scan.raw[1]==200+seq);
        assert(!popAcquisitionScan(scan));
    }
    // Consumers can release an older scan while the next producer slot is in flight.
    now+=1000;acquisitionTimerInterrupt();complete(401,501);
    now+=1000;acquisitionTimerInterrupt();RawScan scan;assert(popAcquisitionScan(scan));
    assert(scan.raw[0]==401&&scan.raw[1]==501);complete(402,502);
    assert(popAcquisitionScan(scan)&&scan.raw[0]==402&&scan.raw[1]==502);
    for(int i=0;i<8;++i){now+=1000;acquisitionTimerInterrupt();complete(600+i,700+i);}
    now+=1000;acquisitionTimerInterrupt();serviceAcquisition();
    assert(controllerCore.faults()&FAULT_ACQ_OVERRUN);
    for(int i=0;i<8;++i){assert(popAcquisitionScan(scan));assert(scan.raw[0]==600+i&&scan.raw[1]==700+i);}
    assert(!popAcquisitionScan(scan));serviceAcquisition();
    bool ended=false;DeviceEvent event;
    while(controllerCore.popEvent(event))if(event.code==ACQUISITION_ENDED){ended=true;assert(event.scheduled==41&&event.acquired==40&&event.overruns==1);}
    assert(ended);std::cout<<"Production 500 Hz ADC slot reservation, channel pairing, ring wrap, overflow and final counts passed\n";
}
