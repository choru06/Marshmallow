"""Actual Mutagen/Pillow observation reuse without bypassing file checks."""
import os
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
import wave
from unittest.mock import patch

from PIL import Image
from mutagen.wave import WAVE
from mutagen.id3 import APIC, TIT2
from apps.native import music_core as core


class InspectionCacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = core.InspectionCache()

    def audio(self, name='clip.wav', tagged=True, broken=False):
        path = self.root / name
        with wave.open(str(path), 'wb') as stream:
            stream.setparams((1,2,8000,0,'NONE','not compressed'))
            stream.writeframes(b'\0\0'*8000)
        if tagged:
            media = WAVE(path)
            media.add_tags()
            media.tags.add(TIT2(encoding=3,text=['작업 음악']))
            art = BytesIO()
            Image.new('RGB',(300,200),'red').save(art,'PNG')
            media.tags.add(APIC(encoding=3,mime='image/png',type=3,desc='',data=b'broken' if broken else art.getvalue()))
            media.save()
        return path

    def test_direct_and_folder_cache_reuse_current_path_and_immutable_fields(self):
        a=self.audio()
        expected=core.inspect_track(a)
        row=core.inspect_track(a,cache=self.cache)
        self.assertEqual(row,expected)
        row['title']='mutated'
        with patch.object(core.mutagen,'File',side_effect=AssertionError('reparsed cached file')):
            self.assertEqual(core.inspect_track(a,cache=self.cache),expected)
            self.assertEqual(core.inspect_folder(self.root,cache=self.cache),([expected],0))
        self.assertEqual(len(self.cache.entries),1)

    def test_name_fallback_same_inode_and_changed_file(self):
        a=self.audio('a.wav',False)
        b=self.root/'b.wav'
        os.link(a,b)
        self.assertEqual(core.inspect_track(a,cache=self.cache)['title'],'a')
        self.assertEqual(core.inspect_track(b,cache=self.cache)['title'],'b')
        self.assertEqual(len(self.cache.entries),2)
        old=a.stat()
        media=WAVE(a)
        media.add_tags()
        media.tags.add(TIT2(encoding=3,text=['changed']))
        media.save()
        os.utime(a,ns=(old.st_atime_ns,old.st_mtime_ns))
        self.assertEqual(core.inspect_track(a,cache=self.cache)['title'],'changed')

    def test_cache_hit_revalidates_path_and_readable_fd(self):
        a=self.audio()
        core.inspect_track(a,cache=self.cache)
        real_open=os.open
        def denied(path, flags, *args, **kwargs):
            if str(path).startswith('/proc/self/fd/'):
                raise PermissionError('fixture')
            return real_open(path,flags,*args,**kwargs)
        with patch.object(core.os,'open',side_effect=denied):
            with self.assertRaises(PermissionError):
                core.inspect_track(a,cache=self.cache)
        def replaced(path, flags, *args, **kwargs):
            fd=real_open(path,flags,*args,**kwargs)
            if path == a and flags & os.O_PATH:
                a.rename(a.with_suffix('.old'))
                self.audio()
            return fd
        with patch.object(core.os,'open',side_effect=replaced):
            with self.assertRaisesRegex(ValueError,'changed-file'):
                core.inspect_track(a,cache=self.cache)

    def test_entry_budget_and_failed_art_not_admitted(self):
        self.cache=core.InspectionCache(max_entries=2,max_bytes=20*1024*1024)
        for i in range(4):
            core.inspect_track(self.audio(f'{i}.wav'),cache=self.cache)
        self.assertEqual(len(self.cache.entries),2)
        self.assertEqual(self.cache.bytes,sum(v[1] for v in self.cache.entries.values()))
        self.assertLessEqual(self.cache.bytes,self.cache.max_bytes)
        self.cache.clear()
        self.assertEqual(self.cache.bytes,0)
        self.assertEqual(core.inspect_track(self.audio('broken.wav',broken=True),cache=self.cache)['art'],b'')
        self.assertEqual(len(self.cache.entries),0)
        tiny=core.InspectionCache(max_bytes=1)
        core.inspect_track(self.root/'0.wav',cache=tiny)
        self.assertEqual(len(tiny.entries),0)

    def test_failed_import_discards_cached_observations(self):
        from concurrent.futures import Future
        from types import SimpleNamespace
        from apps.native.music_host import MusicHost

        core.inspect_track(self.audio(), cache=self.cache)
        self.assertTrue(self.cache.entries)
        future = Future()
        future.set_exception(ValueError('changed-folder'))
        messages = []
        host = SimpleNamespace(_future=future, _inspection_cache=self.cache,
                               _message=messages.append)
        MusicHost._finish(host)
        self.assertIsNone(host._future)
        self.assertFalse(self.cache.entries)
        self.assertEqual(self.cache.bytes, 0)
        self.assertIn('변경', messages[0])
