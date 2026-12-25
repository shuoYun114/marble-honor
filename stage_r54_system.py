"""r53 上合并上游采样、自动亮度、手势重试、刷新率及充电显示修复。"""
import marble_light_queue as queue
import preflight_display as display
from preflight_display import IMAGE, read
from prepare_dsu_r18 import replace_tar_entries
from r47_sim import metadata
from stage_r45_system import _check_source

RELEASE = 'r54-display'


def patch_tree(data):
    return queue.patch_tree(data, read(IMAGE, queue.PATH))


def system_plan(release=RELEASE):
    if release != RELEASE:
        raise ValueError(f'不支持的显示组合 {release}')
    transforms, pins = display.system_plan()
    return (transforms | {queue.PATH: queue.patch, queue.TREE: patch_tree},
            pins | {queue.PATH: queue.TARGET, queue.TREE: queue.TREE_TARGET})


def stage_system(source, destination):
    if source.resolve() == destination.resolve() or destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    replace_tar_entries(source, destination, system_plan()[0])


def check_payloads(image):
    pins = system_plan()[1]
    payloads = {path: read(image, path) for path in pins}
    for path, digest in pins.items():
        _check_source(payloads[path], digest, path)
    if metadata(payloads[queue.PATH]) != payloads[queue.TREE]:
        raise ValueError('亮度采样框架和校验树不匹配')
