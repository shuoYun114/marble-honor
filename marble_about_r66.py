"""r66 Settings overlay with the 16 stock Honor tools already present in data276."""
from hashlib import sha256
from pathlib import Path
import marble_about_r64 as base
import marble_about_r65 as r65_about
from marble_about_r64 import OLD, previous

ROOT = Path(__file__).resolve().parent
PATH = 'overlay/MarblePortAboutR66.apk'
APK = ROOT / 'marble-r66' / PATH
TARGET = '7a9d53113e1648f4d7c24f1ad8b748cd1aaacbfd97bca0d4ebc9aa6c30803f52'
TOOLS = r65_about.TOOLS


def verify(apk):
    if TARGET and sha256(apk.read_bytes()).hexdigest() != TARGET:
        raise ValueError('Unexpected r66 Settings overlay')
    base.verify(apk, 66, TOOLS)


def check_targets(system):
    base.check_targets(system, TOOLS)


if __name__ == '__main__':
    if APK.exists():
        verify(APK)
        print(sha256(APK.read_bytes()).hexdigest())
    else:
        base.build(APK, 66, TOOLS)
        print(sha256(APK.read_bytes()).hexdigest())
