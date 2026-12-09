"""Session telemetry summary, not a diagnostic verdict. No auto-speech."""
import math


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


class TripReport:
    def __init__(self):
        self.state='WAITING'
        self.last=None
        self.seconds=0
        self.peak_c=None
        self.peak_psi=None
        self.mil=None
        self.codes=None
        self.flags={}
        self.bands={}

    def check_bands(self,now,sample):
        # Screening thresholds only, not Ford warning setpoints.
        checks=(('COOLANT HIGH','coolant_c',lambda v:v>=110,10,3),
                ('VOLTAGE LOW','voltage',lambda v:v<11.8,30,15),
                ('VOLTAGE HIGH','voltage',lambda v:v>15.8,30,15))
        for label,key,outside,dwell,gap in checks:
            value=sample.get(key)
            if not number(value) or not outside(value):
                self.bands.pop(label,None)
                continue
            at=now-sample.get('_ages',{}).get(key,0)
            since,last=self.bands.get(label,(at,at-.2))
            if at-last<.1:continue  # Cached repeats are not new evidence.
            if at-last>gap:since=at
            self.bands[label]=(since,at)
            if at-since>=dwell:self.flags[label]=value

    def alerts(self):
        items=[]
        if self.mil is True or self.mil==1:items.append('CHECK ENGINE')
        elif number(self.codes) and self.codes>0:items.append('STORED CODES')
        return items+list(self.flags)

    def observe(self, now, sample):
        rpm=sample.get('rpm')
        running=number(rpm) and rpm>=350
        if running:
            if self.state=='STOPPED':
                self.__init__()
            if self.last is not None and self.state=='RECORDING':
                self.seconds+=min(max(now-self.last,0),1.5)
            self.last=now
            self.state='RECORDING'
            self.check_bands(now,sample)
            temp=sample.get('coolant_c')
            if number(temp):self.peak_c=max(temp,self.peak_c if self.peak_c is not None else temp)
            p=sample.get('boost_psi')
            if number(p) and p>=.05:self.peak_psi=max(p,self.peak_psi or p)
        elif self.last is not None:
            self.bands.clear()
            speed=sample.get('speed_kmh')
            if number(rpm) and rpm==0 and number(speed) and speed==0:self.state='STOPPED'
            elif self.state=='RECORDING' and now-self.last>=3:self.state='SIGNAL LOST'
        for field, key in (('mil','mil_on'),('codes','dtc_count')):
            v=sample.get(key)
            if self.last is not None and (number(v) or isinstance(v,bool)):
                setattr(self,field,v)

    def snapshot(self):
        return {'report_state':self.state, 'report_c':self.peak_c, 'report_psi':self.peak_psi,
                'report_mil':self.mil, 'report_codes':self.codes,
                'report_alert':self.alerts()[0] if self.alerts() else ''}

    def speech(self,celsius=False):
        if self.peak_c is None and self.peak_psi is None and self.mil is None:
            return 'No vehicle data has been recorded for this report.'
        alerts=self.alerts()
        parts=['Quick car check.']
        if self.state=='SIGNAL LOST':parts.append('I only have part of the trip.')
        if alerts:
            for flag in alerts:
                if flag=='CHECK ENGINE':parts.append('Heads up. The check engine light was on.')
                elif flag=='STORED CODES':parts.append(f'The engine computer reported {int(self.codes)} stored codes.')
                elif flag=='COOLANT HIGH':parts.append('Coolant temperature stayed high.')
                else:parts.append('System voltage stayed '+('low' if flag=='VOLTAGE LOW' else 'high')+f', around {self.flags[flag]:.1f} volts.')
        else:
            parts.append('Nothing stood out in the readings I captured.')
        if self.peak_c is not None:
            t=round(self.peak_c if celsius else self.peak_c*1.8+32)
            parts.append(f'Coolant peaked at {t} degrees '+('Celsius.' if celsius else 'Fahrenheit.'))
        if self.mil is None:parts.append('I couldn’t check the fault status.')
        return ' '.join(parts)
