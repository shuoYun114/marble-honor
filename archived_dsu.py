"""r45 至 r49-sim 的发布报告只读副本，以及 r45 实际回读的分区基线。"""

from hashlib import sha256
import json
from pathlib import Path


WORK = Path(__file__).resolve().parent / 'work/dsu'

# 按原发布顺序保留四个共用分区，已与 linux-dsu/DSU 下 r56 的报告核对。
_SHARED = {
    'system_ext.img': dict(bytes=128045056,
                           sha256='9f4aa3979315048c4e2099c195ee4b9286454da8d5877b707ea3771400d26880',
                           crc32='f80a92ed'),
    'product.img': dict(bytes=316825600,
                        sha256='4953510cdabcaf8f2c5c584946188f909dc127eb86654e53b7c28d2ab892e531',
                        crc32='cf5de1ec'),
    'vendor.img': dict(bytes=1626533888,
                       sha256='3d2710033c77caff11f7a86c98ebdbacd3aa51acb2ed659c6d73a488ad7c7520',
                       crc32='c606c12d'),
    'odm.img': dict(bytes=87932928,
                    sha256='de7d4f7220eae0bd25136b49ef6e69e2df2909c5d0486cbf8f57bf1302104e3b',
                    crc32='658c1f1a'),
}

# ZIP 后缀、长度和摘要来自 HANDOFF_LINUX_ANTIGRAVITY.md。system 各项由
# work/dsu/r45 及对应 *-trial 下的 system.img 全量读取计算，运行时无需再读镜像。
_ARCHIVES = {
    'r45': (
        'lirc-nfc-dpi-glass-ai-about', 9778082462,
        '1e69d0660672ceb2bdac9e3bc0aef62c15086fc936d1ff1823080543e5a62e6d',
        dict(bytes=7618744320, sha256='084eda747900fe834aae40be56ed90866c6b4b8ed4e4ec6eb5ac56053cdde5e8',
             crc32='5535d39f'),
    ),
    'r46-compat': (
        'power-nfc-brightness-trial', 9777136286,
        '352bf4f633c58592f59fdf461e89983771d20dd88499f8ca3215281ef13984bc',
        dict(bytes=7617798144, sha256='876afb7cbb703d1307ff482350b6b0c01150fffb6a5ad68ded486acf3fc7769f',
             crc32='9d159be7'),
    ),
    'r47-window': (
        'sim-touch-power-trial', 9777144478,
        '0c981430bfbaf34c079dc87685664f6b6827ca6535e6c7a501a6b32f3920cd65',
        dict(bytes=7617806336, sha256='63fb698f553758800aedf04e3b58800d57f76f47fcae437b01e926f3357b73a1',
             crc32='5bca9af1'),
    ),
    'r48-blur': (
        'sim-touch-power-trial', 9777144478,
        'deea8bf55aea41f3644d9f472478dfbf494a176cbd7d8a43293148f69cfcf2ef',
        dict(bytes=7617806336, sha256='7274634f0f9a858c9fe3bc44bfca01b40cab76521122f95ea5e345649173bbb2',
             crc32='5c76178e'),
    ),
    'r49-sim': (
        'touch-boot-trial', 9777144478,
        '3737ed913c61b43540f83eba0b7e15ace2d7e382ae4d0abd3620315ac5783b9e',
        dict(bytes=7617806336, sha256='85e04e3e28a656317c6e2bb1fba0c4f082a5350c478fb8d4256703d3b432e071',
             crc32='6f7d9814'),
    ),
}

# 独立于存档数据，固定为 build_dsu 及 preflight_r48、r49、r50 的原发布报告摘要。
_REPORT_SHA256 = {
    'r45': '90d98ad7cbf753c05eb0538e82091f62dba98d252a0802612e04d23edeaf7694',
    'r46-compat': 'e2c8a898509e87e3a09192e668d18cceca66f7b9a4ee5d5aa6b43c317868d9a6',
    'r47-window': '7ee2021374cfb5882ab56ad8dfaeb550ed3892b6d9d333f4b50a05013842a36d',
    'r48-blur': 'c7158d53ef696114f1768ae7f3006b88327e04b54f526c16babd3523a9809696',
    'r49-sim': '0cc1fa5c2946a09542e22a82178dbbae5b5b4274e43aafad5017573f6636ff94',
}

# 每个分区实际使用的回读报告目录和 *-verification.json 原文摘要。
_R45_READBACKS = {
    'system': ('r45', 'f3e9ee5771f72c37c71a0d6154dfc94b4144458fce7fadee8c755308f3f72c5a'),
    'system_ext': ('r28', '87824f6ab360238f048749f19a17792d2ca1178a7b8c5732e2c89bdfc89cd683'),
    'product': ('r45', '2368b4c4ed2604868f32909a0aca88c29f279fb98fb09446fdc85e43b4e94820'),
    'vendor': ('r45', 'dda7f7d96e3bb3ad25c7f778aa3aba1e058c0438a1e9a055cabf3b473a134083'),
    'odm': ('r43', '4f8efd958c9be76d8aacb18c79c065e893eaf1a938866da0c05248c46c08c4d9'),
}


def published_report(release: str) -> bytes:
    """按 build_dsu 的原字节格式还原，校验通过才返回。"""
    if release not in _ARCHIVES:
        raise ValueError(f'未存档的 DSU 发布版本 {release}')
    suffix, size, digest, system = _ARCHIVES[release]
    entries = {'system.img': system, **_SHARED}
    report = {
        'archive': f'Marble_MagicOS11_11.0.0.117-Slim_DSU-{release}-{suffix}.zip',
        'archive_bytes': size,
        'sha256': digest,
        'readonly_partition_bytes': sum(entry['bytes'] for entry in entries.values()),
        'entries': entries,
    }
    data = (json.dumps(report, indent=2) + '\n').encode('utf-8')
    if sha256(data).hexdigest() != _REPORT_SHA256[release]:
        raise ValueError(f'{release} 存档发布报告 SHA-256 不匹配')
    return data


def r45_inputs():
    """只读五份回读原文，返回供后续版本替换分区的独立字典和 r45 包名。"""
    published = json.loads(published_report('r45'))
    images = {}
    verified = {}
    for filename, entry in published['entries'].items():
        partition = filename.removesuffix('.img')
        source, pin = _R45_READBACKS[partition]
        directory = WORK / source
        data = (directory / f'{partition}-verification.json').read_bytes()
        if sha256(data).hexdigest() != pin:
            raise ValueError(f'r45 {partition} 回读报告 SHA-256 不匹配')
        local = json.loads(data)
        if any(local[key] != entry[key] for key in ('bytes', 'sha256')):
            raise ValueError(f'r45 {partition} 回读与发布报告不符')
        images[partition] = directory / filename
        verified[partition + '_a'] = local
    return images, verified, published['archive']
