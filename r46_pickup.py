"""marble 抬起唤醒：用小米 Wakeup 传感器向荣耀原有防误触流程提交抬起事件。"""

from r46_brightness import PATH, SOURCE_SHA256, TARGET_SHA256 as BRIGHTNESS_SHA256
from r46_brightness import patch_brightness, patch_magic_dex


TARGET = 'e4f11c4f0cab7976532a5739be8f7292ffa1c6efe3c3e8ac05373de84f71083d'

# PickUpWakeScreenManager.updateDeviceListener 的后半段。v5 为管理器实例，
# v0..v4 依次为 SensorManager、共用监听器、Sensor、速率、Handler。
_REGISTER = bytes.fromhex(
    '5450 4a70 1401 5c26 fa01 1212 '  # 2d: 类型 33171036，明确要求 wakeUp=true
    '6e30 e705 1002 0c02 3802 3000 '  # 33: getDefaultSensor(int, boolean)，不存在则返回
    '5451 4570 5553 3b70 3803 1600 '  # 39: 开关关闭 -> 53
    '7010 d7a2 0500 0a03 3903 1000 '  # 3f: 屏幕可交互 -> 53
    '1233 5454 4070 6e54 ed05 1032 '  # 45: registerListener(..., SENSOR_DELAY_NORMAL, handler)
    '0a00 3800 1b00 1b05 d080 0100 '  # 4b: 仅成功时记录注册
    '2808 0000 '                      # 51: -> 59
    '6e30 ef05 1002 1b05 58b1 0100 '  # 53: unregisterListener(listener, pickup)
    '1a01 dda9 7120 850f 5100 '       # 59: 沿用原日志
).ljust(2 * (0x67 - 0x2d), b'\0')

# PickUpWakeScreenManager$2.onSensorChanged。此监听器只注册 pickup 和 proximity，
# 两类回调均由 mPickUpHandler 串行处理。v2 为外部实例，v4 为事件首值。
_CALLBACK = bytes.fromhex(
    '5432 1870 5440 3b01 6e10 e405 0000 0a00 '  # 00: event.sensor.getType()
    '5444 3d01 1201 4404 0401 '                 # 08: event.values[0]，v1=0
    '1403 5c26 fa01 3330 1c00 '                 # 0d: 非 pickup -> 2c
    '7110 bca2 0200 0a00 3800 1500 '            # 12: 关闭后到达的旧事件忽略 -> 2b
    '7110 c4a2 0200 0a00 3900 0f00 '            # 18: 已亮屏忽略 -> 2b
    '1500 803f 2d00 0400 3900 0900 '            # 1e: 只接受 1.0f，不接受放下事件
    '7110 baa2 0200 0c00 7120 caa2 0200 0e00 '  # 24: wakeupScreenOnIfNeeded(mContext)
    '2d00 0401 3a00 0b00 '                      # 2c: 原始判定 0 <= 距离 < 阈值
    '7110 c1a2 0200 0a00 2e00 0400 3b00 0300 1211 '
    '7120 c2a2 1200 0e00 '                      # 39: handleProximitySensorEvent，内部再次检查启用态
).ljust(2 * 0x3e, b'\0')


def _adapt(dex: bytearray) -> None:
    # 屏幕开关两侧都要调度 updateDeviceListener；设置观察者和原厂初始化检查保留。
    dex[0x4d8cbc:0x4d8cc0] = bytes(4)
    dex[0x4d9300:0x4d9302] = b'\x05\x00'  # outs_size：注册时包括接收者共 5 个寄存器
    dex[0x4d9318:0x4d931c] = bytes.fromhex('5450 4a70')  # 检查 SensorManager 而非 HWExtDeviceManager
    dex[0x4d9366:0x4d93da] = _REGISTER
    dex[0x4d8160:0x4d81dc] = _CALLBACK
    # 接近检测结束后仅注销接近传感器，v0 仍是 mProximitySensor。
    dex[0x4d9098:0x4d909e] = bytes.fromhex('6e30 ef05 6700')


def patch_pickup(content: bytes) -> bytes:
    return patch_magic_dex(patch_brightness(content), BRIGHTNESS_SHA256, TARGET, _adapt)


PATCHES = {PATH: (SOURCE_SHA256, TARGET, patch_pickup)}
