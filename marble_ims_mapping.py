"""在 radio-touch 的电话框架上复核开机 IMS 非空覆盖项的订阅归属。"""
import marble_ims_startup as startup
from marble_radio_death import PATH, TREE, TARGET as SOURCE, TREE_TARGET as TREE_SOURCE, DEX_TARGET as DEX_SOURCE
from r47_sim import metadata
from stage_r45_system import _check_source

TARGET = '5f6e2cf79ea3f4b3d23f5be34260764d3a8bb006481e3642042f4fdfd48ba325'
TREE_TARGET = '0c000ac1cf0afafa0ed0495216ba8089b959a296072248e5fc64807389f53776'
DEX_TARGET = 'b76f3ca103ebdbf2d20c65713a1649166317a873192e7843fc72fc6c62d33e17'


def patch(data):
    return startup.patch_jar(data, SOURCE, TARGET, DEX_SOURCE, DEX_TARGET, mapping=True)


def patch_tree(data, jar):
    _check_source(data, TREE_SOURCE, TREE)
    _check_source(jar, SOURCE, PATH)
    if metadata(jar) != data:
        raise ValueError('radio-touch 电话框架与校验树不一致')
    result = metadata(patch(jar))
    _check_source(result, TREE_TARGET, TREE)
    return result
