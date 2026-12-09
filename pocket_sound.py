"""Short, quiet synthesized cues through the managed PipeWire Pulse output."""
import asyncio
import io
import math
import shutil
import struct
import tempfile
import wave
from pathlib import Path

MODEL=Path(__file__).with_name("voices") / "en_US-lessac-medium.onnx"

CUES = {
    'next': ((590,.035),(790,.045)),
    'prev': ((790,.035),(590,.045)),
    'warm': ((523,.065),(659,.065),(784,.13)),
    'offline': ((480,.075),(320,.12)),
    'alert': ((740,.085),(520,.15)),
}


def wav_for(notes, rate=24000):
    buf=io.BytesIO()
    samples=[]
    for hz,secs in notes:
        n=round(rate*secs)
        for i in range(n):
            a=min(1,i/110,(n-1-i)/240)
            phase=2*math.pi*hz*i/rate
            samples.append(round(2600*a*(.85*math.sin(phase)+.15*math.sin(3*phase))))
        samples.extend([0]*(rate//120))
    with wave.open(buf,'wb') as w:
        w.setparams((1,2,rate,0,'NONE','not compressed'))
        w.writeframes(struct.pack(f'<{len(samples)}h',*samples))
    return buf.getvalue()


class Sound:
    def __init__(self, enabled=True):
        self.enabled=enabled
        self.task=None

    def cue(self,name):
        if self.enabled and (self.task is None or self.task.done()):
            self.task=asyncio.create_task(self._play(wav_for(CUES[name])))

    def speak(self,text):
        if not self.voice_ready():
            return False
        if self.task is None or self.task.done():
            self.task=asyncio.create_task(self._speak(text))
        return True

    @staticmethod
    def voice_ready():
        return bool(shutil.which('piper') and shutil.which('gst-launch-1.0') and
                    MODEL.is_file() and Path(str(MODEL)+'.json').is_file())

    async def _speak(self,text):
        with tempfile.TemporaryDirectory(prefix='fusion-voice-') as temp:
            path=Path(temp)/'report.wav'
            p=None
            try:
                p=await asyncio.create_subprocess_exec('piper','--model',str(MODEL),'--output_file',str(path),
                     stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)
                await asyncio.wait_for(p.communicate((text+'\n').encode()),18)
                if p.returncode==0 and path.exists():await self._play(path.read_bytes(),35)
                else:print('Neural voice did not produce audio.',flush=True)
            except (OSError,TimeoutError) as exc:
                print(f'Neural voice unavailable: {exc}',flush=True)
            finally:
                if p and p.returncode is None:
                    try:p.terminate()
                    except ProcessLookupError:pass
                    await p.wait()

    async def _play(self,data,timeout=3):
        p=None
        try:
            p=await asyncio.create_subprocess_exec('gst-launch-1.0','-q','fdsrc','fd=0','!',
                    'wavparse','!','audioconvert','!','audioresample','!','pulsesink',
                    stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)
            await asyncio.wait_for(p.communicate(data),timeout)
        except (OSError,TimeoutError):
            pass
        finally:
            if p and p.returncode is None:
                try:p.terminate()
                except ProcessLookupError:pass
                await p.wait()

    async def close(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task,return_exceptions=True)
