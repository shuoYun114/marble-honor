"""仅用模拟设备输出，验证新增事件的标签、卡槽和输出范围。"""
import subprocess
import unittest
from test_inspect_r46_sms import filtered


class Diagnostics(unittest.TestCase):
    def test_snapshot(self):
        script = r'''
        dumpsys() { return 0; }
        logcat() {
            while [[ $# -gt 0 && $1 != -e ]]; do shift; done
            [[ $# -ge 2 ]] || return 2
            printf '12-16 09:01:02.300  11  12 I %s\n' \
              'ImsResolver: Initializing cache.' \
              'HwCarrierConfigCardManager: receive ACTION_CFG_UPDATE' \
              'RILJ: [0007]< SIM_IO error 66 [PHONE0]' \
              'RILJ: [0-77]< SIM_IO error 66 [PHONE1]' | grep -E "$2"
        }
        adb() { bash -c "$3"; }
        export -f adb logcat dumpsys
        source ./inspect_r46_sms.sh snapshot
        '''
        out = subprocess.check_output(['bash', '-c', script],text=True).splitlines()
        self.assertEqual(out, ['09:01:02.300 IMS_INITIALIZING','09:01:02.300 CARRIER_RELOAD',
                         '09:01:02.300 slot=0 SIM_IO_INVALID_RESPONSE',
                         '09:01:02.300 slot=1 SIM_IO_INVALID_RESPONSE'])

    def test_noise(self):
        prefix = '12-16 09:01:02.300  11  12 I '
        ok = 'RILJ: [0007]< SIM_IO error 66 [PHONE0]'
        for item in [ok, 'ImsResolver: Initializing cache.', 'HwCarrierConfigCardManager: receive ACTION_CFG_UPDATE']:
            for line in (item+' private', 'Other: '+item, 'Fake'+item, item.replace(': ', ': private ')):
                self.assertEqual(filtered(prefix + line), [])
        for bad in ('[PHONE2]', '[PHONE01]', '[PHONE?]', '[PHONE0] private [PHONE1]'):
            self.assertEqual(filtered(prefix+ok.replace('[PHONE0]',bad)),[])
        for bad in ('SIM_IO error 660', 'SIM_IO error 0', 'SIM_IO_NOTIFY error 66'):
            self.assertEqual(filtered(prefix+ok.replace('SIM_IO error 66',bad)),[])

    def test_network_retries(self):
        prefix = 'E/ServiceWatcher( 123): [network] '
        name = '10200/com.hihonor.lbs/.Synthetic$Inner@2'
        for msg,event in [('unexpected bind failure - retrying later','BIND_RETRY'),
                          (name+' has null binding','com.hihonor.lbs NULL_BINDING'),
                          ('error running operation on '+name,'com.hihonor.lbs OPERATION_FAILED'),
                          (name+' died','com.hihonor.lbs BINDING_DIED'),
                          ('disconnected from '+name,'com.hihonor.lbs DISCONNECTED'),
                          ('Service disconnected too many times, set as unstable : '+name,'com.hihonor.lbs UNSTABLE')]:
            self.assertEqual(filtered(prefix+msg), ['network '+event])
            for bad in (prefix.replace('network','fused')+msg,prefix+msg+' private',
                        prefix.replace('/ServiceWatcher','/OtherServiceWatcher')+msg,prefix+'private '+msg):
                self.assertEqual(filtered(bad),[])
