"""App-scoped eight-pixel telemetry meter; not a warning or shift light."""
import asyncio
from contextlib import suppress
from dbus_fast.errors import DBusError
from pocket_art import KEYS, valid

SCALES = ((20,120),(0,6500),(-20,90),(9,17))
COLORS = {1:(0,144,119), 3:(174,103,24)}
HEAT = ((220,165,18),(235,76,8),(248,16,3))
# Hardware indices run opposite the reading direction on the dashboard.
LEFT_TO_RIGHT = tuple(range(7,-1,-1))


def heat_color(t):
    p=2*min(1,max(0,t))
    i=min(1,int(p))
    return tuple(round(a+(b-a)*(p-i)) for a,b in zip(HEAT[i],HEAT[i+1]))
LED_PATH='/ai/pamir/Lapis1/LedControl'


def pixels_for(page, sample):
    if page==9:return bytes(24)
    metric=page
    value=sample.get('throttle_pct' if page==8 else ('boost_psi' if page==4 else KEYS[metric]))
    if not valid(value):return bytes(24)
    if page==4:
        level=min(1,abs(value)/20)
        pressure_color=(0,156,126) if value>=0 else (75,82,202)
    elif page in (5,6,7,8):
        maximum={5:100,6:45,7:25,8:100}[page]
        level=min(1,abs(value)/maximum)
        pressure_color=(0,144,119) if page in (5,8) else ((110,70,188) if value<0 else (174,103,24))
    else:
        lo,hi=SCALES[metric]
        level=min(1,max(0,(value-lo)/(hi-lo)))
    fill=8*level
    output=bytearray(24)
    for i,hardware_index in enumerate(LEFT_TO_RIGHT):
        strength=round(8*min(1,max(0,fill-i)))/8
        # The whole strip warms with the reading; its advancing tip is warmer still.
        rgb=heat_color(.65*level+.35*i/7) if metric in (0,2) else (pressure_color if page>=4 else COLORS[metric])
        output[3*hardware_index:3*hardware_index+3]=bytes(round(v*strength) for v in rgb)
    return bytes(output)


async def show_strip(bus, service, window, generation, get_pixels):
    loop=asyncio.get_running_loop()
    ttl=15000
    denied='org.freedesktop.DBus.Error.AccessDenied'
    led=token=None
    try:
        async with asyncio.timeout(2):
            proxy=bus.get_proxy_object(service,LED_PATH,await bus.introspect(service,LED_PATH))
            led=proxy.get_interface(service+'.LedControl')
        while True:
            try:
                async with asyncio.timeout(1.5):
                    token=await led.call_acquire(window,generation,ttl)
            except DBusError as e:
                if e.type!=denied: raise
                # A protected effect, Stealth, or first-frame bookkeeping can temporarily deny us.
                await asyncio.sleep(.7)
                continue
            try:
                renew=loop.time()+8
                prev=None
                while True:
                    async with asyncio.timeout(1.5):
                        if loop.time()>=renew:
                            await led.call_renew(token,ttl)
                            renew=loop.time()+8
                        pixels=get_pixels()
                        if pixels!=prev:
                            await led.call_set_pixels(token,[list(pixels[i:i+3]) for i in range(0,24,3)])
                            if prev is None:print('Telemetry LED strip active',flush=True)
                            prev=pixels
                    await asyncio.sleep(.15)
            except DBusError as e:
                # Daemon revokes the grant for system effects and focus changes.
                if e.type!=denied: raise
            finally:
                with suppress(DBusError,TimeoutError):
                    async with asyncio.timeout(.8):await led.call_release(token)
                token=None
    except (DBusError,TimeoutError) as e:
        print(f'Telemetry LED strip unavailable: {e}',flush=True)
