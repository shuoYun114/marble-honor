#!/usr/bin/env bash
# 只统计状态和错误次数，不导出人脸信息、账号、设备名、配对码或原始日志。
set -eu
adb shell -T <<'DEVICE'
if [ ! -f /system/app/HonorShare/HonorShare.apk ]; then
    echo '当前系统没有荣耀分享，跳过荣耀服务诊断。'
    exit 0
fi
echo "SELinux=$(getenforce)  DSU=$(getprop ro.gsid.image_running)"
for s in vendor.facehal touchfeature_v2-hal-1-0; do echo "$s=$(getprop init.svc.$s)"; done
for s in face android.hardware.biometrics.face.IFace/default facerecognition wifip2p cross_device_service; do
    service check "$s"
done
echo "双击设置=$(settings --user current get secure wakeup_double_switch_state)"
for key in gesture_double_tap_enabled gesture_double_tap_state; do
    value=$(cat /sys/class/touch/touch_dev/$key 2>/dev/null) || value=unknown
    echo "$key=$value"
done
echo "P2P=$(getprop msc.wifi.multip2p_capability)"
for pkg in com.hihonor.nearby com.hihonor.android.instantshare com.hihonor.securityserver com.microsoft.appmanager com.microsoft.deviceintegrationservice com.microsoftsdk.crossdeviceservicebroker; do
    if pm list packages --user current -e "$pkg" | grep -qFx "package:$pkg"; then
        echo "$pkg enabled"
    else
        echo "$pkg unavailable"
    fi
done
logcat -b system -b main -d -v brief </dev/null | awk '
/Face configuration exists, but FaceService is null/ {nullface++}
/FaceRecognizeManagerImpl.*(getService binder null|get face recognize service fail)/ {honor++}
/FaceHAL.*(error|failed|timeout)/ {hal++}
/EasyWakeUpManager.*(Double tap node failed|TouchFeature.*(unavailable|failed|rejected))/ {touch++}
/ANR in com.hihonor.nearby/ {nearby++}
/CrossDeviceService YourPhoneMode.*Exception/ {windows++}
END {printf "错误计数  安卓人脸 %d  荣耀人脸 %d  人脸驱动 %d  双击 %d  附近设备无响应 %d  Windows 接口 %d\n", nullface,honor,hal,touch,nearby,windows}'
DEVICE
