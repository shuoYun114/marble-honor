"""只读核对 POCO marble 的 NXP AIDL 备用材料。此处不安装、启动或更新固件。"""

from hashlib import sha256
import subprocess

from inspect_dsu_inputs import verify_image
from prepare_dsu_r18 import WORK


IMAGE = WORK / 'xms-reference/partitions/vendor.img'
VENDOR_SHA256 = 'c1f323e088eddb01ac715c531a117d5acd2a586ef97aed0895228c29b07322e8'
PINS = {
    'bin/hw/android.hardware.nfc-service.nxp': '183d6e669be0b8b1a229217f499d66058b76bb9cf5f8bd5af2a2e1eb897be14e',
    'lib64/nfc_nci_nxp_snxxx.so': '4ed65395da6985efd456d545516ccd7be6aef10e65738e6b432da5979f80f7ff',
    'lib64/libsn100u_fw.so': '168df88d2b9a87a05e9c850cf3a23627021fbf16c1f51d46ee38999cab3cd597',
    'etc/libnfc-nxp.conf': 'e3b3e13bf2aabc82e69ca9ab3a9a7e9821a700f8b5c8aab6563ff4bcb872799d',
    'etc/libnfc-nci.conf': '4a9a17e1903acced2846ce80a350e8d2fa0d55f93aff1f5c36e0032b3be4b5a2',
    'etc/init/nfc-service-nxp.rc': 'e68c0c79c9c725ac1e0c310e2a141691ad515f5b1d96ab6e860dbfa299f9c762',
    'etc/vintf/manifest/nfc-service-nxp.xml': '2600ecaa356280a54330e4166d4eadb95250c228ce5f23e95b7a128dc3123558',
}


def main():
    verify_image(IMAGE, 'marble_global OS3.0.4.0.VMRMIXM', 2102714368, VENDOR_SHA256)
    for path, expected in PINS.items():
        data = subprocess.run(['debugfs', '-R', f'cat /{path}', IMAGE],
                              capture_output=True, check=True).stdout
        if sha256(data).hexdigest() != expected:
            raise ValueError(f'备用 HAL 文件摘要不符：{path}')
        print(f'{path}: {expected}')


if __name__ == '__main__':
    main()
