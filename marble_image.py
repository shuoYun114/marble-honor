"""只读定位未压缩 DSU 分区，兼容 ZIP64 本地头、成品目录和裸镜像。"""
from pathlib import Path
import subprocess
from zipfile import ZIP_STORED, ZipFile

from build_dsu import check_local_header


class Image:
    def __init__(self, path, part='system'):
        image = Path(path)
        name = part + '.img'
        if image.is_dir():
            if (image / name).is_file():
                image /= name
            else:
                candidates = list(image.glob('*.zip'))
                if len(candidates) != 1:
                    raise ValueError(f'目录中需要唯一的 ZIP 文件 {image}')
                image = candidates[0]
        self.path = image
        self.offset = 0
        if image.suffix == '.zip':
            with image.open('rb') as stream, ZipFile(stream) as archive:
                entries = [e for e in archive.infolist() if e.filename == name]
                if len(entries) != 1:
                    raise ValueError(f'分区缺失或重复 {name}')
                entry = entries[0]
                if entry.compress_type != ZIP_STORED or entry.flag_bits & 9 or entry.file_size != entry.compress_size:
                    raise ValueError(f'不支持的分区存储方式 {name}')
                end = check_local_header(stream, entry, entry.header_offset)
                if end > archive.start_dir:
                    raise ValueError(f'分区越界 {name}')
                self.offset = end - entry.file_size

    def dump(self, path, option='--cat'):
        command = ['dump.erofs', f'--offset={self.offset}', option, '--path=/' + path, self.path]
        result = subprocess.run(command, capture_output=True, check=True)
        # 当前版本在路径不存在时仍返回 0，必须检查标准错误。
        if result.stderr:
            raise ValueError(f'文件缺失或 EROFS 读取失败 {path} {result.stderr.decode(errors="replace")}')
        return result.stdout

    def children(self, directory):
        listing = self.dump(directory, '--ls').decode().splitlines()
        header = next(i for i, line in enumerate(listing) if line.split() == ['NID', 'TYPE', 'FILENAME'])
        names = {line.split(None, 2)[2] for line in listing[header + 1:] if line.strip()}
        if not {'.', '..'} <= names:
            raise ValueError('目录清单不完整 ' + directory)
        return names
