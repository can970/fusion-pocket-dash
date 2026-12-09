"""Local dashboard. Demo is generated in-browser; live data never falls back to demo."""
import argparse
import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FIELDS = ('coolant_c', 'rpm', 'intake_c', 'voltage', 'boost_psi', 'load_pct', 'spark_deg', 'stft_pct', 'ltft_pct',
          'throttle_pct', 'rear_o2_v', 'speed_kmh', 'mil_on', 'dtc_count')
state = {'sample': {}, 'seen': {}, 'state': 'waiting'}
MAX_AGE = 4.0
SLOW_AGE = 12.0
lock = threading.Lock()


def ingest(proc):
    try:
        for line in proc.stdout:
            try:
                message = json.loads(line)
                sample = {k: message.get(k) for k in FIELDS}
            except (ValueError, AttributeError):
                continue
            with lock:
                now=time.monotonic()
                for k,v in sample.items():
                    if v is not None:
                        state['sample'][k]=v
                        state['seen'][k]=now
                state['state']='connected' if any(v is not None for v in sample.values()) else 'no_vehicle_data'
    finally:
        with lock:
            state.update(sample={}, seen={}, state='disconnected')


def supervise(address, stop):
    delay=4
    while not stop.is_set():
        with lock:
            state.update(sample={}, seen={}, state='connecting')
        # An unpaired Vgate can disappear from BlueZ's cache after disconnect.
        # Discovery does not connect to anything; obd.py matches only this address.
        try:
            info=subprocess.run(['bluetoothctl','info',address],capture_output=True,text=True,timeout=3)
            if '\n\tName:' not in info.stdout:
                subprocess.run(['bluetoothctl','--timeout','3','scan','le'],
                               stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5)
        except (OSError,subprocess.TimeoutExpired):
            pass
        if stop.is_set():return
        started=time.monotonic()
        with subprocess.Popen([sys.executable,'-u',str(ROOT/'obd.py'),'--address',address,'--interval','.9'],
                              stdout=subprocess.PIPE,text=True) as proc:
            reader=threading.Thread(target=ingest,args=(proc,))
            reader.start()
            while proc.poll() is None and not stop.wait(.5):
                pass
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
            reader.join()
        delay=4 if time.monotonic()-started>20 else min(20,delay*2)
        stop.wait(delay)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/':
            body, kind = (ROOT/'index.html').read_bytes(), 'text/html; charset=utf-8'
        elif self.path == '/api/sample':
            with lock:
                now=time.monotonic()
                ages={k:round(now-t,2) for k,t in state['seen'].items() if now-t<=(MAX_AGE if k in ('boost_psi','coolant_c','rpm','speed_kmh') else (22 if k in ('throttle_pct','rear_o2_v','mil_on','dtc_count') else SLOW_AGE))}
                sample={k:state['sample'][k] for k in ages}
                payload={'fresh':bool(sample), 'state':state['state'] if state['state']!='connected' or sample else 'stale',
                         'sample':sample,'age_seconds':ages}
            body, kind = json.dumps(payload).encode(), 'application/json'
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Type', kind)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError,ConnectionResetError):
            pass

    def log_message(self, *_):
        pass


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--port',type=int,default=8787)
    p.add_argument('--address',help='Explicit BLE address of your OBD adapter (omit for demo only)')
    args = p.parse_args()
    stop=threading.Event()
    worker=None
    with ThreadingHTTPServer(('127.0.0.1',args.port),Handler) as server:
        if args.address:
            worker=threading.Thread(target=supervise,args=(args.address,stop),daemon=True)
            worker.start()
        try:
            print(f'Fusion Dash: http://localhost:{args.port}',flush=True)
            server.serve_forever()
        finally:
            stop.set()
            if worker:
                worker.join(timeout=6)
