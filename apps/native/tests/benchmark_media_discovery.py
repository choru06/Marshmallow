# SPDX-License-Identifier: MIT
"""Benchmark production media folder discovery on real directories and WAVs.
python -m apps.native.tests.benchmark_media_discovery /tmp/photos-baseline.py /tmp/music-baseline.py
Requires the normal native app runtime dependencies.
"""
import importlib.util
import math
from pathlib import Path
import random
import sys
import tempfile
import time
import wave
from apps.native import photos, music_core

def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module

def capture(f):
    try:
        return 'ok', f()
    except (OSError, ValueError) as error:
        return type(error).__name__, str(error)

def wav(path):
    with wave.open(str(path), 'wb') as f:
        f.setparams((1,2,8000,0,'NONE','not compressed'))
        f.writeframes(b'\0\0'*800)

def main():
    a = load(sys.argv[1], 'apps.native.photos_baseline')
    b = load(sys.argv[2], 'apps.native.music_baseline')
    rng = random.Random(789)
    names = ['.','..','.jpg','..jpg','...jpg','..wav','.wav','.hidden.wav','a.wav.',
             'a.JPG','a.','a..','é.JPG','한글.wav','😀.BMP','a\\b.jpg','a\udcff.wav']
    names += [''.join(rng.choices('aA. -_é한😀\udcff', k=rng.randrange(1,30))) +
              rng.choice(['','.jpg','.JPG','.jpeg','.webp','.bmp','.mp3','.wav','.FLAC','.m4a',
                          '.OPUS','.ogg','.blend','.','..','.\n']) for _ in range(50000)]
    checked = 0
    for name in names:
        for module, photo in ((photos, True), (music_core, False)):
            old = Path(name).suffix.lower() in module.SUFFIXES and (not photo or not name.startswith('.'))
            dot = name.rfind('.')
            new = dot > 0 and name[dot:].lower() in module.SUFFIXES and (not photo or not name.startswith('.'))
            assert old == new, repr(name)
            checked += 1
    print('suffix parity', checked, flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for case,n,media in [('empty',5000,0),('mixed',4900,40),('small',20,2),('dense',200,100)]:
            folder = root / case
            folder.mkdir()
            for i in range(n):
                (folder / f'파일-{i}.blend').touch()
            for i in range(media):
                (folder / f'사진-{i}.JPG').touch()
                wav(folder / f'음원-{i}.WAV')
            if case != 'empty':
                for name in ['.jpg','.hidden.jpg','a.jpg.','a..JPEG','a\\b.PNG','x.webp','..jpg']:
                    (folder / name).touch()
                for name in ['.wav','..wav','.hidden.wav','a.wav.','a..wav','a\\b.WAV']:
                    wav(folder / name)
                (folder / 'dir.jpg').mkdir()
                (folder / 'dir.wav').mkdir()
                (folder / 'link.jpg').symlink_to(folder / 'a..JPEG')
                (folder / 'link.wav').symlink_to(folder / 'a..wav')
            for old,new in ((a.list_photos, photos.list_photos), (b.inspect_folder, music_core.inspect_folder)):
                assert capture(lambda:old(folder)) == capture(lambda:new(folder))
                reps = 10 if case=='small' else 1
                def run(f):
                    t = time.perf_counter_ns()
                    for _ in range(reps):
                        f(folder)
                    return (time.perf_counter_ns()-t)/1e6
                for _ in range(5):
                    run(old);run(new)
                x,y=[],[]
                for i in range(101):
                    if i%2:
                        y.append(run(new));x.append(run(old))
                    else:
                        x.append(run(old));y.append(run(new))
                q=lambda v:[round(sorted(v)[math.ceil(len(v)*k)-1],4) for k in (.5,.95,.99)]
                print(case,old.__name__,reps,q(x),q(y),flush=True)
        p=root/'limit';p.mkdir()
        for i in range(501):
            (p/f'{i}.jpg').touch()
        assert capture(lambda:a.list_photos(p))==capture(lambda:photos.list_photos(p))==('ValueError','photo-limit')
        p=root/'musiclimit';p.mkdir()
        for i in range(257):
            (p/f'{i}.wav').touch()
        assert capture(lambda:b.inspect_folder(p))==capture(lambda:music_core.inspect_folder(p))==('ValueError','folder-limit')
        p=root/'entrylimit';p.mkdir()
        for i in range(5001):
            (p/f'{i}.blend').touch()
        for old,new in ((a.list_photos,photos.list_photos),(b.inspect_folder,music_core.inspect_folder)):
            assert capture(lambda:old(p))==capture(lambda:new(p))==('ValueError','folder-limit')


if __name__ == '__main__':
    main()
