"""Repeat actual metadata reads: python -m apps.native.tests.benchmark_music_inspection."""
from io import BytesIO
from pathlib import Path
import random
import statistics
import tempfile
import time
import wave
from PIL import Image
from mutagen.wave import WAVE
from mutagen.id3 import APIC, TIT2, TPE1, TALB
from apps.native import music_core as core


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        paths=[]
        rng=random.Random(99)
        pic=Image.frombytes('RGB',(768,768),rng.randbytes(768*768*3))
        out=BytesIO()
        pic.save(out,'PNG')
        for i in range(64):
            path=root/f'track{i}.wav'
            paths.append(path)
            with wave.open(str(path),'wb') as f:
                f.setparams((1,2,8000,0,'NONE','not compressed'))
                f.writeframes(b'\0\0'*8000)
            m=WAVE(path)
            m.add_tags()
            m.tags.add(TIT2(encoding=3,text=[f'작업 {i}']))
            m.tags.add(TPE1(encoding=3,text=['Artist']))
            m.tags.add(TALB(encoding=3,text=['Album']))
            m.tags.add(APIC(encoding=3,mime='image/png',type=3,desc='',data=out.getvalue()))
            m.save()
        expected=[core.inspect_track(p) for p in paths]
        for warm in (False,True):
            samples=[[],[]]
            for i in range(6):
                for k in ([0,1] if i%2==0 else [1,0]):
                    cache=core.InspectionCache() if k else None
                    if warm and cache is not None:
                        for path in paths:
                            core.inspect_track(path,cache=cache)
                    start=time.perf_counter_ns()
                    result=[core.inspect_track(p,cache=cache) for p in paths]
                    elapsed=(time.perf_counter_ns()-start)/1e6
                    assert result==expected
                    if i:
                        samples[k].append(elapsed)
            print('warm' if warm else 'cold',samples,[statistics.median(v) for v in samples])


if __name__=='__main__':
    main()
