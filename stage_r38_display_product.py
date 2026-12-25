"""Stage r38 display density and the signed adaptive icon mask overlay."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory

from prepare_dsu_r7_product import add
from prepare_dsu_r18 import WORK, replace_tar_entries
from stage_r33_agp_default import patch_prop
from stage_r38_density import TRANSFORMS, PROP_PATH

ICON_PATH = 'overlay/MarblePortIconMask.apk'
ICON_SHA256 = 'f5241f50faff0af5517082ac7ef25ca647da17da9dcb2bd61fd5753e37e64032'
PAYLOAD_SHA256 = {
    PROP_PATH: '733fec0acf737dba0944f84c1728f17ad07baed1871d1e69a975bf71dd1fabec',
    'etc/displayconfig/display_id_4630946370515662721.xml': '9ee62622de3f0c1f480a99e22abe46a71d2aa63b5cf287ed131819ea93dc93e7',
    'etc/displayconfig/display_id_4630946480857061761.xml': '872260027e1fb373bb76b38d79dd297ff3d0a20a202e7795616f18a13f1a1067',
    ICON_PATH: ICON_SHA256,
}


def stage_product(destination: Path):
    icon = (WORK / 'r38/icon-mask/MarblePortIconMask.apk').read_bytes()
    if sha256(icon).hexdigest() != ICON_SHA256:
        raise ValueError('r38 icon mask APK does not match the signed release pin')
    transforms = {**TRANSFORMS, PROP_PATH: lambda value: TRANSFORMS[PROP_PATH](patch_prop(value))}
    with TemporaryDirectory(dir=destination.parent) as tmp:
        scratch = Path(tmp) / 'product.tar'
        replace_tar_entries(WORK / 'r29/product.tar', scratch, transforms)
        with tarfile.open(scratch, 'a', format=tarfile.PAX_FORMAT) as archive:
            if any(item.name.removeprefix('./') == ICON_PATH for item in archive):
                raise ValueError(f'TAR already contains {ICON_PATH}')
            add(archive, ICON_PATH, BytesIO(icon), len(icon))
        scratch.replace(destination)
