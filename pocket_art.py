"""Pure 1-bit raster artwork for the 400x240 device display."""
import math
import struct
import zlib

W, H = 400, 240
PAGES = ('COOLANT', 'ENGINE', 'INTAKE', 'VOLTAGE', 'OVERVIEW', 'ENGINE LOAD', 'SPARK ADV', 'FUEL TRIM', 'AIR / O2', 'TRIP REPORT')
KEYS = ('coolant_c', 'rpm', 'intake_c', 'voltage', 'boost_psi', 'load_pct', 'spark_deg', 'stft_pct', 'ltft_pct')
ORDER = (4,5,6,8,7,2,9)
PAGE_FIELDS = {4: ('boost_psi','rpm'), 5: ('load_pct','coolant_c'),
               6: ('spark_deg',), 7: ('stft_pct','ltft_pct'),
               2: ('intake_c','voltage'), 8: ('throttle_pct','rear_o2_v'),
               9: ('report_state','report_c','report_psi','report_mil','report_codes','report_alert','voice_hint')}
FONT = dict(zip('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-./<>:', (
 '0E111F1111 1E111E111E 0F1010100F 1E1111111E 1F101E101F 1F101E1010'
 ' 0F1013110F 11111F1111 1F0404041F 070202120C 11121C1211 101010101F'
 ' 111B151111 1119151311 0E1111110E 1E111E1010 0E1115110F 1E111E1211'
 ' 0F100E011E 1F04040404 111111110E 1111110A04 1111151B11 110A040A11'
 ' 110A040404 1F0204081F 0E1315110E 040C04040E 0E11020C1F 1E0106011E'
 ' 12121F0202 1F101E011E 06101E110E 1F02040808 0E110E110E 0E110F010E'
 ' 00001F0000 0000000004 0102040810 0204080402 0804020408 0004000400').split()))

class Canvas:
    def __init__(self):
        self.data = bytearray([255]) * (W*H//8)
    def px(self,x,y,black=True):
        if 0<=x<W and 0<=y<H:
            i=y*(W//8)+x//8
            bit=128>>(x%8)
            self.data[i]=(self.data[i]&~bit) if black else (self.data[i]|bit)
    def box(self,x,y,w,h,black=True):
        for j in range(y,y+h):
            for i in range(x,x+w): self.px(i,j,black)
    def line(self,x,y,a,b,w=1,black=True):
        n=max(abs(a-x),abs(b-y),1)
        for i in range(n+1):
            self.box(round(x+(a-x)*i/n)-w//2,round(y+(b-y)*i/n)-w//2,w,w,black)
    def text(self,x,y,s,scale=2,black=True):
        for ch in s:
            shape=FONT.get(ch,'0000000000')
            for row in range(5):
                v=int(shape[2*row:2*row+2],16)
                for c in range(5):
                    if v&(16>>c): self.box(x+c*scale,y+row*scale,scale,scale,black)
            x+=scale*6
    def disc(self,cx,cy,r,black=True):
        for y in range(-r,r+1):
            dx=math.isqrt(r*r-y*y)
            self.box(cx-dx,cy+y,dx*2+1,1,black)
    def png(self):
        def chunk(kind,data):
            return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data))
        rows=b''.join(b'\0'+self.data[y*50:(y+1)*50] for y in range(H))
        return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>2I5B',W,H,1,0,0,0,0))+chunk(b'IDAT',zlib.compress(rows))+chunk(b'IEND',b'')

DEMO = dict(coolant_c=88,rpm=1240,intake_c=31,voltage=14.2,boost_psi=8.4)

def valid(v):
    return isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)


def text_value(page, value, celsius):
    if page in (0,2):
        return (str(round(value if celsius else value*1.8+32)) if valid(value) else '--', 'DEG C' if celsius else 'DEG F')
    if page==1:
        return (str(round(value)) if valid(value) else '--', 'RPM')
    return (f'{value:.1f}' if valid(value) else '--', 'MODULE V')


DIGITS = dict(zip('0123456789-.', (
    '0E11131519110E 040C040404040E 0E11010204081F 1E01010601011E '
    '02060A121F0202 1F101E0101110E 0608101E11110E 1F010204080808 '
    '0E11110E11110E 0E11110F01020C 0000001F000000 00000000000606').split()))


def numeric(c,x,y,word,s):
    for ch in word:
        glyph=DIGITS[ch]
        for j in range(7):
            row=int(glyph[j*2:j*2+2],16)
            for i in range(5):
                if row&(16>>i): c.box(x+i*s,y+j*s,s,s,False)
        x+=6*s


def right(c,x,y,s):
    c.text(x-len(s)*12+2,y,s,2,False)


def render(page, sample, demo, celsius=False, sound=True, peak=None):
    c=Canvas()
    c.data[:]=bytes(len(c.data))
    home=page==4
    title='OVERVIEW' if home else ('TEMPS / VOLTS' if page==2 else PAGES[page])
    c.text(20,13,'FUSION // '+title,2,False)
    visible_keys=PAGE_FIELDS[page]
    state='DEMO' if demo else ('' if page==9 else ('LIVE' if any(valid(sample.get(k)) for k in visible_keys) else 'NO DATA'))
    right(c,380,13,state)
    c.line(20,34,379,34,1,False)
    if home:
        boost=sample.get('boost_psi')
        n=f'{boost:.1f}' if valid(boost) else '--'
        c.text(20,54,'VACUUM' if valid(boost) and boost<=-.05 else 'BOOST',2,False)
        numeric(c,20,78,n,min(11,240//(len(n)*6)))
        c.text(20,160,'PSI',2,False)
        c.line(263,52,263,169,1,False)
        c.text(279,54,'ENGINE RPM',1,False)
        rpm,unit=text_value(1,sample.get('rpm'),celsius)
        numeric(c,279,91,rpm,min(5,102//(len(rpm)*6)))
        c.text(279,140,unit,2,False)
        if valid(peak):c.text(145,160,f'PEAK {peak:.1f}',1,False)
    elif page==9:
        c.text(20,48,sample.get('report_alert') or sample.get('report_state','WAITING'),2,False)
        for x,label,value,unit in (
            (20,'PEAK COOLANT',*text_value(0,sample.get('report_c'),celsius)),
            (211,'PEAK BOOST',f"{sample['report_psi']:.1f}" if valid(sample.get('report_psi')) else '--','PSI')):
            c.text(x,76,label,1,False)
            numeric(c,x,92,value,min(7,156//(6*len(value))))
            c.text(x,148,unit,1,False)
        mil=sample.get('report_mil'); codes=sample.get('report_codes')
        if mil is not None:
            c.text(20,165,'ENGINE LIGHT '+('ON' if mil else 'OFF')+(f' / {int(codes)} CODES' if valid(codes) else ''),1,False)
        c.text(211,165,sample.get('voice_hint','A / READ WHEN PARKED'),1,False)
    elif page in (2,5,7,8):
        left,right_value=(sample.get(k) for k in PAGE_FIELDS[page])
        if page==8:
            cards=(('THROTTLE',str(round(left)) if valid(left) else '--','PERCENT'),
                   ('REAR O2',f'{right_value:.2f}' if valid(right_value) else '--','VOLTS'))
        elif page==2:
            temp,unit=text_value(2,left,celsius)
            cards=(('INTAKE',temp,unit),('MODULE',f'{right_value:.1f}' if valid(right_value) else '--','VOLTS'))
        elif page==5:
            temp,unit=text_value(0,right_value,celsius)
            cards=(('ENGINE LOAD',str(round(left)) if valid(left) else '--','PERCENT'),
                   ('COOLANT',temp,unit))
        else:
            cards=tuple((label,f'{v:.1f}' if valid(v) else '--','PERCENT / B1')
                        for label,v in (('SHORT TERM',left),('LONG TERM',right_value)))
        for x,(label,n,unit) in zip((20,211),cards):
            c.text(x,54,label,2,False)
            numeric(c,x,79,n,min(8,160//(len(n)*6)))
            c.text(x,153,unit,2,False)
        c.line(190,52,190,169,1,False)
    elif page==6:
        val=sample.get(KEYS[page])
        numeric(c,20,62,f'{val:.1f}' if valid(val) else '--',11)
        c.text(20,153,'DEGREES',2,False)
    else:
        n,u=text_value(page,sample.get(KEYS[page]),celsius)
        numeric(c,20,62,n,11 if len(n)<=5 else 8)
        c.text(20,153,u,2,False)
    c.line(20,188,379,188,1,False)
    index=ORDER.index(page)
    previous='REPORT' if index==0 else 'PREV'
    c.text(20,201,'< '+previous,1,False)
    c.text(133,201,f'{index+1:02d}/{len(ORDER):02d}',1,False)
    for i in range(len(ORDER)):
        c.box(178+i*9,202,5,2 if i!=index else 4,False)
    c.text(342,201,'NEXT >',1,False)
    if page!=9 and sample.get('report_alert'):
        c.text(260,201,'CHECK REPORT',1,False)
    return c


def swipe(page,code):
    return ORDER[(ORDER.index(page)+{7:-1,8:1}.get(code,0))%len(ORDER)]
