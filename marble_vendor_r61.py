"""r61 vendor SELinux 增量策略：补齐 hal_face_default 与相机子域的最小 Enforcing 权限。"""
from pathlib import Path

from stage_r45_system import _check_source

POLICY = 'etc/selinux/vendor_sepolicy.cil'
FACE_RC = 'etc/init/android.hardware.biometrics.face-service.facehal.rc'
VENDOR_SOURCE_SHA256 = '681f0cba5005b46110625876e28f479a79b1d30646bdc73becc56c2984aaccdb'
SOURCE = '40821f55b53f4ab18c53ebf8060aa340d028cf759b5c4c1503c648054d5e617a'
FACE_RC_SOURCE = '5731d94d768220a29f49da89d77fa3722317a0e6d9ba6dce0759f099df93ba87'

# 按 Android 的约束补齐客户端角色和域转换
# 1) 不使用 execute_no_trans，而是为 posix_spawn("/proc/self/exe", ["--facehal-camera-worker", ...])
#    定义非 halserverdomain 最小权限子域 hal_face_camera_worker 并执行标准域转换；
# 2) 不直接 allow hal_graphics_allocator_hwservice_32_0，而是加入标准 hal_graphics_allocator_client 属性。
ADDITION = """
;; r61 facehal Enforcing 最小权限补全
(type hal_face_camera_worker)
(roletype object_r hal_face_camera_worker)
(typeattributeset domain (hal_face_camera_worker))
(typeattributeset marble_worker (hal_face_camera_worker))
(typeattributeset halclientdomain (hal_face_default hal_face_camera_worker))
(allow hal_face_default hal_face_camera_worker (memfd_file (read write getattr map)))
(allow hal_face_camera_worker hal_face_default (memfd_file (read write getattr map)))
(typeattributeset hal_graphics_allocator_client (hal_face_default hal_face_camera_worker))

(allow hal_face_default hal_face_camera_worker (process (transition sigkill sigstop signal siginh rlimitinh)))
(dontaudit hal_face_default hal_face_camera_worker (process (noatsecure)))
(allow hal_face_default hal_face_camera_worker (fd (use)))
(allow hal_face_default hal_face_camera_worker (fifo_file (ioctl read write getattr)))
(allow hal_face_default hal_face_camera_worker (unix_stream_socket (ioctl read write getattr)))
(allow hal_face_camera_worker hal_face_default_exec (file (read getattr map execute open entrypoint)))
(typetransition hal_face_default hal_face_default_exec process hal_face_camera_worker)
(allow hal_face_camera_worker hal_face_default (fd (use)))
(allow hal_face_camera_worker hal_face_default (fifo_file (ioctl read write getattr)))
(allow hal_face_camera_worker hal_face_default (unix_stream_socket (ioctl read write getattr)))
(allow hal_face_camera_worker hal_face_default (process (sigchld)))

(allow hal_face_default vendor_file_32_0 (dir (ioctl read getattr lock open watch watch_reads search)))
(allow hal_face_default vendor_file_32_0 (file (ioctl read getattr lock map execute open watch watch_reads)))
(allow hal_face_default same_process_hal_file_32_0 (dir (ioctl read getattr lock open watch watch_reads search)))
(allow hal_face_default same_process_hal_file_32_0 (file (ioctl read getattr lock map execute open watch watch_reads)))
(allow hal_face_default face_vendor_data_file_32_0 (dir (ioctl read write create getattr setattr lock append map unlink rename open watch watch_reads add_name remove_name search)))
(allow hal_face_default face_vendor_data_file_32_0 (file (ioctl read write create getattr setattr lock append map unlink rename open watch watch_reads)))
(allow hal_face_default proc_uptime_32_0 (file (read getattr open)))
(allow hal_face_default gpu_device_32_0 (chr_file (ioctl read write getattr map open)))
(allow hal_face_default ion_device_32_0 (chr_file (ioctl read write getattr lock append map open watch watch_reads)))
(allow hal_face_default dmabuf_system_heap_device_32_0 (chr_file (ioctl read getattr lock map open watch watch_reads)))
(allow hal_face_default vendor_dmabuf_system_heap_device (chr_file (ioctl read getattr lock map open watch watch_reads)))
(allow hal_face_default fwk_camera_hwservice_32_0 (hwservice_manager (find)))
(allow hal_face_default hidl_token_hwservice_32_0 (hwservice_manager (find)))
(allow hal_face_default hal_graphics_mapper_hwservice_32_0 (hwservice_manager (find)))
(allow hal_face_default hal_graphics_allocator_default (binder (call transfer)))
(allow hal_graphics_allocator_default hal_face_default (binder (transfer)))
(allow hal_face_default hal_graphics_allocator_default (fd (use)))
(allow hal_face_default system_app_32_0 (binder (call transfer)))
(allow system_app_32_0 hal_face_default (binder (call transfer)))
(allow hal_face_default system_app_32_0 (fd (use)))
(allow system_app_32_0 hal_face_default (fd (use)))
(allow hal_face_default surfaceflinger_32_0 (binder (call transfer)))
(allow surfaceflinger_32_0 hal_face_default (binder (transfer)))
(allow hal_face_default surfaceflinger_32_0 (fd (use)))
(allow hal_face_default surfaceflinger_service_32_0 (service_manager (find)))
(allow hal_face_default self (process (execmem)))

(allow hal_face_camera_worker hwservicemanager_32_0 (binder (call transfer)))
(allow hwservicemanager_32_0 hal_face_camera_worker (binder (call transfer)))
(allow hal_face_camera_worker hwservicemanager_prop_32_0 (file (read getattr map open)))
(allow hal_face_camera_worker servicemanager_32_0 (binder (call transfer)))
(allow servicemanager_32_0 hal_face_camera_worker (binder (call transfer)))
(allow hal_face_camera_worker fwk_camera_hwservice_32_0 (hwservice_manager (find)))
(allow hal_face_camera_worker hidl_token_hwservice_32_0 (hwservice_manager (find)))
(allow hal_face_camera_worker hal_graphics_mapper_hwservice_32_0 (hwservice_manager (find)))
(allow hal_face_camera_worker cameraserver_service_32_0 (service_manager (find)))
(allow hal_face_camera_worker cameraserver_32_0 (binder (call transfer)))
(allow cameraserver_32_0 hal_face_camera_worker (binder (call transfer)))
(allow hal_face_camera_worker cameraserver_32_0 (fd (use)))
(allow hal_face_camera_worker hal_graphics_allocator_default (binder (call transfer)))
(allow hal_graphics_allocator_default hal_face_camera_worker (binder (transfer)))
(allow hal_face_camera_worker hal_graphics_allocator_default (fd (use)))
(allow hal_face_camera_worker gpu_device_32_0 (chr_file (ioctl read write getattr map open)))
(allow hal_face_camera_worker ion_device_32_0 (chr_file (ioctl read write getattr lock append map open watch watch_reads)))
(allow hal_face_camera_worker dmabuf_system_heap_device_32_0 (chr_file (ioctl read getattr lock map open watch watch_reads)))
(allow hal_face_camera_worker vendor_dmabuf_system_heap_device (chr_file (ioctl read getattr lock map open watch watch_reads)))
(allow hal_face_camera_worker system_app_32_0 (binder (call transfer)))
(allow system_app_32_0 hal_face_camera_worker (binder (call transfer)))
(allow hal_face_camera_worker system_app_32_0 (fd (use)))
(allow system_app_32_0 hal_face_camera_worker (fd (use)))
(allow hal_face_camera_worker surfaceflinger_32_0 (binder (call transfer)))
(allow surfaceflinger_32_0 hal_face_camera_worker (binder (transfer)))
(allow hal_face_camera_worker surfaceflinger_32_0 (fd (use)))
(allow hal_face_camera_worker surfaceflinger_service_32_0 (service_manager (find)))
(allow hal_face_camera_worker proc_uptime_32_0 (file (read getattr open)))
(allow hal_face_camera_worker vendor_file_32_0 (dir (ioctl read getattr lock open watch watch_reads search)))
(allow hal_face_camera_worker vendor_file_32_0 (file (ioctl read getattr lock map execute open watch watch_reads)))
(allow hal_face_camera_worker same_process_hal_file_32_0 (dir (ioctl read getattr lock open watch watch_reads search)))
(allow hal_face_camera_worker same_process_hal_file_32_0 (file (ioctl read getattr lock map execute open watch watch_reads)))
(allow hal_face_camera_worker vendor_configs_file_32_0 (dir (read getattr search open)))
(allow hal_face_camera_worker vendor_configs_file_32_0 (file (read getattr map open)))

;; r61 Linux 5.10 GKI memfd/tmpfs 与相机 worker 帧缓冲双向最小权限补全
;; 说明：5.10 GKI 内核 memfd_create 走 tmpfs file 域转换，不将 hal_face_default_tmpfs
;; 归入 file_type 以避免触发旧 vendor hal_allocator_default 对 file_type 的历史 execute 冲突，
;; 仅显式授予 tmpfs_32_0 filesystem associate 与父子/相机/图形分配器的最小读写映射权限。
(type hal_face_default_tmpfs)
(roletype object_r hal_face_default_tmpfs)
(allow hal_face_default_tmpfs tmpfs_32_0 (filesystem (associate)))
(typetransition hal_face_default tmpfs_32_0 file hal_face_default_tmpfs)
(typetransition hal_face_camera_worker tmpfs_32_0 file hal_face_default_tmpfs)
(allow hal_face_default hal_face_default_tmpfs (file (create read write getattr setattr map append lock unlink open)))
(allow hal_face_camera_worker hal_face_default_tmpfs (file (create read write getattr setattr map append lock unlink open)))
(allow cameraserver_32_0 hal_face_default_tmpfs (file (read write getattr map)))
(allow hal_graphics_allocator_default hal_face_default_tmpfs (file (read write getattr map)))
(allow hal_face_default self (memfd_file (create read write getattr setattr map append lock)))
(allow hal_face_default hal_face_camera_worker (memfd_file (setattr append lock)))
(allow hal_face_camera_worker hal_face_default (memfd_file (setattr append lock)))
(allow cameraserver_32_0 hal_face_camera_worker (fd (use)))
(allow hal_face_camera_worker cameraserver_32_0 (memfd_file (read write getattr map)))
(allow cameraserver_32_0 hal_face_camera_worker (memfd_file (read write getattr map)))
(allow hal_face_camera_worker cameraserver_tmpfs_32_0 (file (read write getattr map)))
(allow hal_face_camera_worker system_app_32_0 (memfd_file (read write getattr map)))
(allow system_app_32_0 hal_face_camera_worker (memfd_file (read write getattr map)))
(allow hal_face_default system_app_32_0 (memfd_file (read write getattr map)))
(allow system_app_32_0 hal_face_default (memfd_file (read write getattr map)))
(allow hal_graphics_allocator_default hal_face_camera_worker (fd (use)))
(allow hal_face_camera_worker hal_graphics_allocator_default (memfd_file (read write getattr map)))
(allow hal_graphics_allocator_default hal_face_camera_worker (memfd_file (read write getattr map)))
(allow surfaceflinger_32_0 hal_face_camera_worker (fd (use)))
(allow surfaceflinger_32_0 hal_face_default (fd (use)))
"""

# 新 worker 必须是 domain。仅从九条会引入历史冲突的通用授权中排除它，
# 不改变既有类型的权限、不修改任何禁止规则。平台独立解析时排除属性为空。
# 宿主未找到 secilc/libsepol，静态差集不代替目标编译。ODM 三摘要均为
# mitsuha-hook，预计开机重新编译 CIL，仍需真机 Enforcing 验收。
PLAT = 'system/etc/selinux/plat_sepolicy.cil'
PUBLIC = 'etc/selinux/plat_pub_versioned.cil'
SOURCES = {PLAT: '4e64cdd75942060ac3440caf62b36142d9a90659426b9f415a6df9fd391cff37',
           PUBLIC: '6159017431b3b8c24601cd5bc9587df411583b238210f980b18279a3f6d05d50', POLICY: SOURCE}
EXCLUDE = {
    PLAT: ('domain self (lockdown', 'domain device_config_media_native_prop (file',
           'domain cgroup_desc_file (file', 'base_typeattr_412 shell_exec (file',
           'base_typeattr_412 toolbox_exec (file'),
    PUBLIC: ('domain zoneinfo_data_file_32_0 (file', 'domain zoneinfo_data_file_32_0 (dir',
             'domain system_data_file_32_0 (dir'),
    POLICY: ('midasd domain (binder',),
}
GROUPS = """
(typeattribute marble_worker)
(typeattribute marble_other_domains)
(typeattribute marble_other_exec_domains)
(typeattributeset marble_other_domains (and (domain) (not (marble_worker))))
(typeattributeset marble_other_exec_domains (and (base_typeattr_412) (not (marble_worker))))
"""


def restrict(content, path):
    _check_source(content, SOURCES[path], path)
    text = content.decode()
    for prefix in EXCLUDE[path]:
        start = '(allow ' + prefix + ' '
        if text.count(start) != 1:
            raise ValueError(f'通用授权定位不唯一 {prefix}')
        replacement = start.replace(' domain ', ' marble_other_domains ').replace(
            ' base_typeattr_412 ', ' marble_other_exec_domains ')
        text = text.replace(start, replacement)
    return (text + (GROUPS if path == PLAT else '')).encode()


TARGET = '96f529c512498491788946ad9712c130430ddd0fee2e8eefe929fb18ce6119c0'
TARGETS = {
    PLAT: '1128bd37a231fcfe1c427dc76947bc93cb3160d43fe4062c197733e93b79f10d',
    PUBLIC: 'd8d50efac0cdd8320f8b102b783a55be83a662d651ba8b4f3e3ed69b2eeba9e1',
    POLICY: TARGET,
}


def patch(content: bytes, path=POLICY) -> bytes:
    result = restrict(content, path)
    if path == POLICY:
        result += ADDITION.encode()
    _check_source(result, TARGETS[path], path)
    return result


def apply_policy(tree, path):
    target = tree / path
    target.write_bytes(patch(target.read_bytes(), path))


def apply(tree: Path) -> None:
    """校验 r59 vendor 解包树中的策略与 facehal.rc 基线，并应用 r61 策略补丁。"""
    rc_data = (tree / FACE_RC).read_bytes()
    _check_source(rc_data, FACE_RC_SOURCE, FACE_RC)
    if b'mkdir /data/vendor_de/0/facedata 0770 system system encryption=None' not in rc_data:
        raise ValueError('facehal.rc 缺少 facedata 目录初始化声明')
    apply_policy(tree, PUBLIC)
    apply_policy(tree, POLICY)
