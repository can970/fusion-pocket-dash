"""Native Fusion Dash, using the Lapis app-window service."""
import argparse
import asyncio
import json
import math
import socket
import struct
from urllib.request import urlopen
from dbus_fast import BusType
from dbus_fast.aio import MessageBus
from pocket_art import DEMO, KEYS, ORDER, PAGE_FIELDS, render, swipe, valid
from pocket_led import pixels_for, show_strip
from pocket_sound import Sound
from trip_report import TripReport

SERVICE='ai.pamir.Lapis1'
PATH='/ai/pamir/Lapis1/AppWindowManager'
HEADER=struct.Struct('<4sHHHHIIIQQQII')


def sample_at(port):
    try:
        with urlopen(f'http://127.0.0.1:{port}/api/sample',timeout=.8) as response:
            d=json.load(response)
        if d.get('fresh') and isinstance(d.get('sample'),dict):
            ages=d.get('age_seconds',{})
            return {k:v for k,v in d['sample'].items() if k not in ('rpm','speed_kmh') or ages.get(k,999)<=2.5} | {'_ages':ages}
    except (OSError,ValueError):
        pass
    return {}


async def run(args):
    client,daemon=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
    with client,daemon:
        client.setblocking(False)
        bus=await MessageBus(bus_type=BusType.SYSTEM,negotiate_unix_fd=True).connect()
        receiver=strip=None
        sound=Sound(not args.mute)
        try:
            proxy=bus.get_proxy_object(SERVICE,PATH,await bus.introspect(SERVICE,PATH))
            manager=proxy.get_interface(SERVICE+'.AppWindowManager')
            caps=await manager.call_get_capabilities()
            if tuple(caps[:5])!=(1,400,240,50,'MONO_1BPP_MSB_FIRST'):
                raise RuntimeError(f'Unsupported display: {caps}')
            input_caps=await manager.call_get_input_capabilities()
            if not input_caps&2: raise RuntimeError('No focused fingerprint input')
            flags=1|8|(4 if input_caps&1 else 0)
            path=await manager.call_create_window('Fusion Pocket Dash','barPlot',daemon.fileno())
            daemon.close()
            print(f'Registered {path}; select Fusion Pocket Dash in the Lapis app switcher.',flush=True)
            loop=asyncio.get_running_loop()
            page,seq=4,0
            visible=pending=sent=None
            celsius=False
            sample={}
            trip=TripReport()
            voice_hint='A / READ WHEN PARKED'
            next_sample=0
            started=loop.time()
            last_render=0
            warm_played=False
            was_live=False
            peak=None
            receiver=asyncio.create_task(loop.sock_recv(client,HEADER.size+1))
            while True:
                done,_=await asyncio.wait({receiver},timeout=.09 if visible else .5)
                if receiver in done:
                    packet=receiver.result()
                    if not packet:return
                    if len(packet)!=HEADER.size: raise RuntimeError('Unexpected packet size')
                    magic,ver,kind,size,ef,win,gen,vis,_,token,_,payload,reserved=HEADER.unpack(packet)
                    if (magic,ver,size,payload,reserved)!=(b'LPFW',1,HEADER.size,0,0): raise RuntimeError('Unexpected packet header')
                    identity=(win,gen,vis,token)
                    if kind==2:
                        visible=identity if ef&1 else None
                        pending=sent=None
                        if strip is not None:
                            strip.cancel()
                            await asyncio.gather(strip,return_exceptions=True)
                            strip=None
                    elif kind==4 and identity==visible and strip is None:
                        strip=asyncio.create_task(show_strip(bus,SERVICE,win,gen,lambda:pixels_for(page,sample)))
                    elif kind==3 and identity==visible:pending=identity
                    elif kind==5 and identity==visible:sent=None
                    elif kind==6:return
                    elif kind==8 and identity==visible and not ef&256:
                        code=ef&255
                        new=swipe(page,code)
                        if new!=page:
                            page=new
                            sound.cue('next' if code==8 else 'prev')
                            print(f'Fingerprint: page {ORDER.index(page)+1}/{len(ORDER)}',flush=True)
                        elif code==2:
                            if page!=9:celsius=not celsius
                            elif valid(sample.get('speed_kmh')) and sample['speed_kmh']>0:
                                voice_hint='PARK TO READ'
                            elif not sound.speak(trip.speech(celsius)):
                                voice_hint='VOICE UNAVAILABLE'
                            else:voice_hint='A / REPLAY'
                        elif code==10:
                            sound.enabled=not sound.enabled
                            if sound.enabled:sound.cue('next')
                    receiver=asyncio.create_task(loop.sock_recv(client,HEADER.size+1))
                now=loop.time()
                if (visible or not args.demo) and now>=next_sample:
                    next_sample=now+.25
                    if args.demo:
                        t=(now-started)%32
                        sample={**DEMO,'coolant_c':round(20+68*min(t/22,1)),
                                'rpm':round(900+2700*(.5+.5*math.sin(t*.63))),
                                'boost_psi':round(2+12*math.sin(t*.63),1),
                                'load_pct':round(47+38*math.sin(t*.63)), 'spark_deg':round(18+11*math.sin(t),1),
                                'stft_pct':round(4*math.sin(t),1), 'ltft_pct':1.6,
                                'intake_c':round(24+8*min(t/22,1)),
                                'voltage':round(14.1+.15*math.sin(t/4),1)}
                        if t>=22 and not warm_played:
                            warm_played=True
                            sound.cue('warm')
                    else:
                        sample=await asyncio.to_thread(sample_at,args.port)
                        live=any(valid(sample.get(k)) for k in KEYS)
                        if was_live and not live:sound.cue('offline')
                        was_live=live
                    previous_alerts=set(trip.alerts())
                    trip.observe(now,sample)
                    if not args.demo and visible and set(trip.alerts())-previous_alerts:
                        sound.cue('alert')
                    sample.update(trip.snapshot(),voice_hint=voice_hint)
                boost=sample.get('boost_psi')
                if not valid(boost):peak=None
                elif boost>0:peak=max(peak or 0,boost)
                displayed=tuple(sample.get(k) for k in PAGE_FIELDS[page])
                if page==4:displayed+= (peak,)
                key=(page,celsius,displayed,sound.enabled,sample.get('report_alert'))
                if pending and key!=sent and now-last_render>=.08:
                    last_render=now
                    win,gen,vis,token=pending
                    pixels=render(page,sample,args.demo,celsius,sound.enabled,peak).data
                    seq+=1
                    header=HEADER.pack(b'LPFW',1,1,HEADER.size,flags,win,gen,vis,seq,token,0,len(pixels),0)
                    await loop.sock_sendall(client,header+pixels)
                    sent=key
                    pending=None
        finally:
            if receiver is not None:
                receiver.cancel()
                await asyncio.gather(receiver,return_exceptions=True)
            if strip is not None:
                strip.cancel()
                await asyncio.gather(strip,return_exceptions=True)
            await sound.close()
            bus.disconnect()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--demo',action='store_true',help='use marked simulated values')
    p.add_argument('--port',type=int,default=8787)
    p.add_argument('--mute',action='store_true',help='start with app sounds off')
    asyncio.run(run(p.parse_args()))
