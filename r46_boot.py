"""marble 第二屏视频兼容候选，保留原有 8 秒时序、进度提示和服务。"""

from functools import lru_cache
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from prepare_dsu_r18 import WORK
from stage_r45_system import _check_source


PATH = 'product_h/etc/media/bootanim.mp4'
SOURCE = 'b6bb983b7ebe0caeb5866cde42bd893e62829547df2dc3fb7e12d375214b03b5'
TARGET = '53635b9a37953762cc4563b37de813533d3dd6a298f4889c55b9cde40e3c0be7'
COMPANIONS = {
    'product_h/etc/media/vbootanim.conf': '89590c81a2c5bf6644bce3fde8bb516e99d4cad2e23bb0ff77f5993346a5fe5e',
    'product_h/etc/media/bootanimation.zip': 'f7c2a6364c2fd368bd4de9bb3ed022297d5f31ecd63ea9f853e2300f1e394daf',
}


def check_companions(image: Path):
    for path, digest in COMPANIONS.items():
        data = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + path, image])
        _check_source(data, digest, path)


@lru_cache(maxsize=1)
def patch_video(data: bytes) -> bytes:
    _check_source(data, SOURCE, PATH)
    with TemporaryDirectory() as tmp:
        src, dst = Path(tmp) / 'source.mp4', Path(tmp) / 'bootanim.mp4'
        src.write_bytes(data)
        # 贴合 1080 宽面板，上下各留 12 px，保证 4:2:0 的色度对齐。循环起点单独编码关键帧。
        subprocess.run([
            'ffmpeg', '-v', 'error', '-xerror', '-nostdin', '-threads', '1', '-filter_threads', '1',
            '-i', src, '-an', '-map_metadata', '-1', '-vf',
            'scale=1080:2376:flags=lanczos+accurate_rnd+bitexact,pad=1080:2400:0:12:black,setsar=1',
            '-c:v', 'libx264', '-preset', 'fast', '-crf', '16', '-profile:v', 'main', '-level:v', '5.1',
            '-bf', '0', '-threads', '1', '-g', '30', '-keyint_min', '1', '-sc_threshold', '0',
            '-force_key_frames', '6.1', '-pix_fmt', 'yuv420p', '-movflags', '+faststart',
            '-fflags', '+bitexact', '-flags:v', '+bitexact', '-n', dst,
        ], check=True)
        result = dst.read_bytes()
        _check_source(result, TARGET, PATH)
        return result


if __name__ == '__main__':
    image = WORK / 'r45/system.img'
    destination = WORK / 'r46-boot'
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    check_companions(image)
    source = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + PATH, image])
    with TemporaryDirectory(dir=WORK) as tmp:
        pending = Path(tmp) / 'candidate'
        pending.mkdir()
        video = pending / 'bootanim.mp4'
        video.write_bytes(patch_video(source))
        _check_source(video.read_bytes(), TARGET, PATH)
        pending.rename(destination)
    print(f'第二屏候选：{destination}/bootanim.mp4，SHA-256 {TARGET}')
