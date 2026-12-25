"""Build the r9 product tar with a scoped Bluetooth compatibility configuration."""
from io import BytesIO
from pathlib import Path
import tarfile

from prepare_dsu_r7_product import ROOT, add

WORK = ROOT / 'work/dsu/r9'
SOURCE = ROOT / 'work/dsu/r8/product.tar'
CONFIG_PATH = 'etc/sysconfig/marble-bluetooth.xml'
CONFIG = b'''<?xml version="1.0" encoding="utf-8"?>
<config>
    <component-override package="com.hihonor.iconnect">
        <component class=".ConnectService" enabled="false" />
    </component-override>
</config>
'''


def main():
    WORK.mkdir(exist_ok=True)
    pending = WORK / 'product.tar.partial'
    with tarfile.open(SOURCE, 'r|') as before:
        with tarfile.open(pending, 'w|', format=tarfile.PAX_FORMAT) as after:
            for member in before:
                if member.name.removeprefix('./') == CONFIG_PATH:
                    raise ValueError(f'Unexpected pre-existing sysconfig {CONFIG_PATH}')
                content = before.extractfile(member) if member.isfile() else None
                after.addfile(member, content)
            add(after, CONFIG_PATH, BytesIO(CONFIG), len(CONFIG))
    pending.replace(WORK / 'product.tar')


if __name__ == '__main__':
    main()
