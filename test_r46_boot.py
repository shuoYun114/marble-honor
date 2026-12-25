"""对照 r45 的播放时序检查第二屏视频兼容候选。"""

from fractions import Fraction
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from prepare_dsu_r18 import WORK
import r46_boot as boot
from stage_r46_system import system_plan


IMAGE = WORK / 'r45/system.img'


class BootPlanTests(unittest.TestCase):
    def test_isolated_variants(self):
        transforms, pins = system_plan('r46-compat')
        self.assertIs(transforms.pop(boot.PATH), boot.patch_video)
        self.assertEqual(pins.pop(boot.PATH), boot.TARGET)
        self.assertEqual((transforms, pins), system_plan('r46-avatar'))
        _, defaults = system_plan()
        self.assertEqual(set(defaults), set(pins))
        self.assertEqual([p for p in pins if pins[p] != defaults[p]], ['system/framework/services.jar'])
        self.assertNotIn(boot.PATH, defaults)

    def test_unknown_release(self):
        with self.assertRaises(ValueError):
            system_plan('r46-comapt')


def read(name):
    return subprocess.check_output(['dump.erofs', '--cat', '--path=/product_h/etc/media/' + name, IMAGE])


@unittest.skipUnless(IMAGE.is_file() and all(map(shutil.which, ('ffmpeg', 'ffprobe', 'dump.erofs'))),
                     '需 r45 基线、ffmpeg 和 erofs-utils')
class BootTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.video = Path(temp.name) / 'bootanim.mp4'
        cls.original = read('bootanim.mp4')
        cls.video.write_bytes(boot.patch_video(cls.original))
        cls.config = dict(line.split('=', 1) for line in read('vbootanim.conf').decode().splitlines()
                          if line and not line.startswith('#'))
        info = subprocess.check_output(['ffprobe', '-v', 'error', '-show_streams', '-show_packets',
                                        '-show_entries', 'packet=pts_time,flags:stream', '-of', 'json', cls.video])
        parsed = json.loads(info)
        cls.stream, = parsed['streams']
        cls.packets = parsed['packets']

    def test_pins_and_companions(self):
        boot.check_companions(IMAGE)
        for invalid in (self.original[:-1], self.video.read_bytes()):
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                boot.patch_video(invalid)

    def test_native_size_and_profile(self):
        stream = self.stream
        self.assertEqual((stream['width'], stream['height']), (1080, 2400))
        self.assertEqual(stream['sample_aspect_ratio'], '1:1')
        self.assertEqual((stream['codec_name'], stream['profile'], stream['pix_fmt']), ('h264', 'Main', 'yuv420p'))
        self.assertLessEqual(stream['level'], 51)
        self.assertEqual(stream['has_b_frames'], 0)

    def test_loop_is_keyframe(self):
        self.assertEqual(self.config['VIDEO_PLAY_SUPPORT'], '1')
        self.assertEqual(self.config['VIDEO_FILE'], self.video.name)
        start = int(self.config['LOOP_START_TIME'])
        self.assertEqual(start, int(self.config['PART0_STOP_TIME']))
        keys = {round(float(p['pts_time']) * 1000) for p in self.packets if 'K' in p['flags']}
        self.assertIn(start, keys)
        self.assertIn(0, keys)

    def test_timing_and_motion(self):
        self.assertEqual(Fraction(self.stream['avg_frame_rate']), 60)
        self.assertEqual(Fraction(self.stream['duration']) * 1000, int(self.config['MANDATORY_PLAYING_TIME']))
        self.assertEqual(len(self.packets), 480)
        for i, packet in enumerate(self.packets):
            self.assertAlmostEqual(float(packet['pts_time']), i / 60, places=5)
        # 解码后的小图分别检查开场和循环段，避免黑帧或单帧占位通过。
        data = subprocess.check_output(['ffmpeg', '-v', 'error', '-xerror', '-i', self.video,
                                        '-vf', 'scale=90:200:flags=area,format=gray', '-f', 'rawvideo', '-'])
        frames = [data[i:i+18000] for i in range(0, len(data), 18000)]
        self.assertEqual(len(frames), 480)
        self.assertGreater(len(set(frames[:366])), 100)
        self.assertGreater(len(set(frames[366:])), 20)
        start = int(self.config['LOOP_START_TIME'])
        seek = subprocess.check_output(['ffmpeg', '-v', 'error', '-xerror', '-ss', f'{start}ms',
                                        '-i', self.video, '-vf', 'scale=90:200:flags=area,format=gray',
                                        '-f', 'rawvideo', '-'])
        self.assertEqual(len(seek), (480 - 366) * 18000)
        self.assertTrue(seek == data[366 * 18000:], '循环定位后解码帧与连续播放不符')
