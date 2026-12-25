import subprocess
import unittest


def filtered(text):
    return subprocess.check_output(['awk', '-f', 'inspect_r46_sms.awk'],
                                   text=True, input=text).splitlines()


class InspectTests(unittest.TestCase):
    def test_vendor_slot_snapshot_only(self):
        stub = r'''
        dumpsys() {
            [[ $1 == hwCarrierConfig ]] || return 0
            printf '%s\n' 'Slot Id = 0' 'CarrierInfo: no carrier info' 'SimFileInfo:no sim card' \
                'Config Values : ' 'private' 'Slot Id = 1' 'CarrierInfo = private, ModemOpName=private' \
                'SimFileInfo = payload private' 'Config Values : null' 'SimFileInfo:no sim card' \
                'Slot Id = 2' 'SimFileInfo = private' 'CarrierInfo = private'
        }
        logcat() { return 0; }
        adb() { bash -c "$3"; }
        export -f adb logcat dumpsys
        source ./inspect_r46_sms.sh snapshot
        '''
        self.assertEqual(subprocess.check_output(['bash', '-c', stub], text=True).splitlines(),
                         ['slot=0 sim_record=absent carrier_record=absent',
                          'slot=1 sim_record=present carrier_record=present'])

    def test_vendor_incomplete_or_unavailable(self):
        for sample, expected in [('', []), ('Permission Denial: private', []),
                                 ('Slot Id = 0\nSimFileInfo = private\nSlot Id = 1\nCarrierInfo: no carrier info',
                                  ['slot=0 sim_record=present carrier_record=unknown',
                                   'slot=1 sim_record=unknown carrier_record=absent']),
                                 ('Slot Id = 1\nSlot Id = 99\nSimFileInfo = private',
                                  ['slot=1 sim_record=unknown carrier_record=unknown'])]:
            with self.subTest(sample=sample):
                result = subprocess.check_output(['awk', '-v', 'vendor=1', '-f', 'inspect_r46_sms.awk'],
                                                 text=True, input=sample)
                self.assertEqual(result.splitlines(), expected)

    def test_vendor_rejects_other_dump_formats(self):
        sample = 'Slot Id = 1\nConfig Values : \nListener={slotId=0, subId=7, state=READY, reason=private}\n'
        result = subprocess.check_output(['awk', '-v', 'vendor=1', '-f', 'inspect_r46_sms.awk'],
                                         text=True, input=sample)
        self.assertEqual(result.splitlines(), ['slot=1 sim_record=unknown carrier_record=unknown'])

    def test_opkey_property_only_reports_visibility(self):
        stub = r'''
        dumpsys() { return 0; }
        logcat() { return 0; }
        getprop() {
            [[ $# == 1 ]] || return 3
            case $1 in
            persist.sys.opkey0) printf 'private\n' ;;
            persist.sys.opkey1) printf '  \n' ;;
            *) return 3 ;;
            esac
        }
        adb() { bash -c "$3"; }
        export -f adb logcat dumpsys getprop
        source ./inspect_r46_sms.sh snapshot
        '''
        output = subprocess.check_output(['bash', '-c', stub], text=True)
        self.assertEqual(output.splitlines(), ['slot=0 opkey=visible', 'slot=1 opkey=empty_or_hidden'])
        failed = stub.replace("printf 'private\\n'", "printf 'private\\n'; return 1")
        self.assertEqual(subprocess.check_output(['bash', '-c', failed], text=True).splitlines(),
                         ['slot=0 opkey=unknown', 'slot=1 opkey=empty_or_hidden'])

    def test_mandatory_record_bits(self):
        prefix = '12-14 08:04:00.001  11  12 I HwCarrierConfigCardManager: [0] recordFlag check fail, recordFlag=0x'
        expected = ['MCCMNC,ICCID,IMSI', 'ICCID,IMSI', 'MCCMNC,IMSI', 'IMSI', 'MCCMNC,ICCID', 'ICCID', 'MCCMNC']
        for high in range(0, 128, 8):
            for bits, names in enumerate(expected):
                self.assertEqual(filtered(prefix + format(high + bits, 'x')),
                                 ['08:04:00.001 slot=0 RECORDS_PENDING missing_flags=' + names])
        for bad in ['7', '7f', '5 private', 'ff', '', 'g', '00002', '2,']:
            self.assertEqual(filtered(prefix + bad), [])

    def test_ordinary_rules_and_sim_updates_snapshot(self):
        stub = r'''
        dumpsys() { return 0; }
        logcat() {
            while [[ $# -gt 0 && $1 != -e ]]; do shift; done
            printf '12-14 08:04:00.001  11  12 I HwCarrierConfigCardManager: %s\n' \
                '[0]updateGImsi mccmnc=private' '[0]updateGMCCMNC mccmnc=private' \
                '[1]updateCImsi mccmnc=private' '[0]no need to call updateSimFileInfo' \
                '[1]no need to call updateSimFileInfo private' '[1]HW_CARRIER_SERVICE_INITED' \
                '[1]HW_CARRIER_FILE_AFTER_LOADED' '[1] recordFlag check fail, recordFlag=0x7a' | grep -E "$2"
        }
        adb() { bash -c "$3"; }
        export -f adb logcat dumpsys
        source ./inspect_r46_sms.sh snapshot
        '''
        self.assertEqual(subprocess.check_output(['bash', '-c', stub], text=True).splitlines(),
                         ['08:04:00.001 slot=0 GSM_IMSI_UPDATE', '08:04:00.001 slot=0 GSM_MCCMNC_UPDATE',
                          '08:04:00.001 slot=1 CDMA_IMSI_UPDATE', '08:04:00.001 slot=0 NO_EXTRA_SUBMIT',
                          '08:04:00.001 slot=1 SERVICE_INIT_RECHECK', '08:04:00.001 slot=1 AFTER_LOADED_RECHECK',
                          '08:04:00.001 slot=1 RECORDS_PENDING missing_flags=MCCMNC,IMSI'])

    def test_ims_subscription_and_connector(self):
        self.assertEqual(filtered('''12-14 08:04:00.001  11  12 I ImsResolver: Received CCC for slot 0 and sim state 5, ignoring.
12-14 08:04:00.002  11  12 I ImsResolver: Received Carrier Config Changed for SlotId: 1, SubId: 7, sim state: 5
12-14 08:04:00.003  11  12 I ImsResolver: Received Carrier Config Changed for SlotId: 0, SubId: -1, sim state: 1
12-14 08:04:00.004  11  12 I ImsServiceController: subId changed for slot: 1, -1 -> 7
12-14 08:04:00.005  11  12 I ImsServiceController: subId changed for slot: 0, 9 -> -1
12-14 08:04:00.006  11  12 D ImsSmsDispatcher [1]: ImsManager: connection ready.
12-14 08:04:00.007  11  12 D ImsSmsDispatcher [0]: ImsManager: connection unavailable, reason=3
12-14 08:04:00.008  11  12 I ImsServiceController: subId changed for slot: 0, 9 -> -1 private
12-14 08:04:00.009  11  12 I ImsResolver: Received Carrier Config Changed for SlotId: 2, SubId: 7, sim state: 5
12-14 08:04:00.010  11  12 I Other: subId changed for slot: 0, -1 -> 7
12-14 08:04:00.011  11  12 D ImsSmsDispatcher [1]: private ImsManager: connection ready.
'''), ['08:04:00.001 slot=0 CONFIG_IGNORED', '08:04:00.002 slot=1 CONFIG_WITH_SUB',
       '08:04:00.003 slot=0 CONFIG_NO_SUB', '08:04:00.004 slot=1 IMS_SUB_MAPPED',
       '08:04:00.005 slot=0 IMS_SUB_INVALID', '08:04:00.006 slot=1 IMS_CONNECTOR_READY',
       '08:04:00.007 slot=0 IMS_CONNECTOR_UNAVAILABLE'])

    def test_snapshot_ims_buffers_and_expression(self):
        stub = r'''
        dumpsys() { return 0; }
        logcat() {
            [[ " $* " == *" -b main "* && " $* " == *" -b radio "* ]] || return 2
            while [[ $# -gt 0 && $1 != -e ]]; do shift; done
            [[ $# -ge 2 ]] || return 2
            printf '%s\n' '12-14 08:04:00.001  11  12 I ImsResolver: Received CCC for slot 1 and sim state 5, ignoring.' \
              '12-14 08:04:00.002  11  12 I ImsServiceController: subId changed for slot: 0, -1 -> 9' \
              '12-14 08:04:00.003  11  12 D ImsSmsDispatcher [0]: ImsManager: connection ready.' | grep -E "$2"
        }
        adb() { bash -c "$3"; }
        export -f adb logcat dumpsys
        source ./inspect_r46_sms.sh snapshot
        '''
        self.assertEqual(subprocess.check_output(['bash', '-c', stub], text=True).splitlines(),
                         ['08:04:00.001 slot=1 CONFIG_IGNORED', '08:04:00.002 slot=0 IMS_SUB_MAPPED',
                          '08:04:00.003 slot=0 IMS_CONNECTOR_READY'])

    def test_gms_location_provider_exact_package(self):
        self.assertEqual(filtered('''    network provider:
      target service=1000/com.google.android.gms/.private
I/ServiceWatcher( 132): [network] connected to {com.google.android.gms/.private}
I/ServiceWatcher( 132): [network] connected to {com.google.android.gms.test/.private}
'''), ['network com.google.android.gms', 'network com.google.android.gms CONNECTED'])

    def test_reject_body_events_and_strip_listener_suffix(self):
        self.assertEqual(filtered('''    Listener={slotId=0, subId=7, state=AVAILABLE,reason=SYNTHETIC}
12-13 13:27:21.681  123  321 I ImsSmsDispatcher [0]: private [1]: SMS received pdu size=14
12-13 13:27:21.682  123  321 I HwCarrierConfigCardManager: [1]private [0]updateIccid iccid=private
12-13 13:27:21.683  123  321 D RILJ: UNSOL_INCOMING_IMS_SMS_STATUS_REPORT [PHONE0]
12-13 13:27:21.684  123  321 D RILJ: private UNSOL_RESPONSE_NEW_SMS [PHONE0]
12-13 13:27:21.685  123  321 D RILJ: [UNSL]< UNSOL_RESPONSE_NEW_SMS [PHONE1]
12-13 13:27:21.686  123  321 D RILJ: UNSOL_INCOMING_IMS_SMS [PHONE0]
12-13 13:27:21.687  123  321 D RILJ: UNSOL_RESPONSE_NEW_SMS2 [PHONE1]
'''), ['Listener={slotId=0, subId=7, state=AVAILABLE,',
       '13:27:21.685 slot=1 UNSOL_RESPONSE_NEW_SMS', '13:27:21.686 slot=0 UNSOL_INCOMING_IMS_SMS'])

    def test_radio_failure_only_slot_and_category(self):
        self.assertEqual(filtered("""12-13 13:27:21.681  123  321 E RILJ: RadioProxy getService/setResponseFunctions failed. [PHONE0]
12-13 13:27:21.682  123  321 E RILJ: getRadioProxy: mRadioProxy == null [PHONE0]
12-13 13:27:21.683  123  321 E RILJ: ServiceProxy getService/setResponseFunctions: android.os.RemoteException: private [PHONE1]
12-13 13:27:21.684  123  321 E RILJ: getRadioServiceProxy: serviceProxy == null [PHONE1]
12-13 13:27:21.685  123  321 E RILJ: getRadioProxy: mRadioProxy == null [PHONE2]
12-13 13:27:21.686  123  321 E RILJ: private getRadioProxy: mRadioProxy == null [PHONE0]
12-13 13:27:21.687  123  321 E RILJ: getRadioProxy: mRadioProxy == null [PHONE0] private
12-13 13:27:21.688  123  321 E ImsService: getRadioProxy: mRadioProxy == null [PHONE0]
12-13 13:27:21.689  123  321 D RILJ: getRadioProxy: mRadioProxy == null [PHONE1]
"""), ['13:27:21.681 slot=0 RADIO_PROXY_FAILED', '13:27:21.682 slot=0 RADIO_PROXY_EMPTY',
       '13:27:21.683 slot=1 RADIO_SERVICE_FAILED', '13:27:21.684 slot=1 RADIO_SERVICE_EMPTY'])

    def test_snapshot_retains_both_slots(self):
        # Android logcat 会在 argv 内再次按空格拆分标签，限制为 -s 时无法匹配完整标签。
        stub = r'''
        dumpsys() { return 0; }
        logcat() {
            local args=" $* "
            [[ $args == *" -b radio "* && $args == *" -d "* ]] || return 2
            if [[ $args != *" -s "* ]]; then
                printf '%s\n' '12-13 13:27:21.688  123  321 I ImsSmsDispatcher [0]: SMS received pdu size=12' \
                              '12-13 13:27:21.690  123  321 I ImsSmsDispatcher [1]: SMS received pdu size=82' \
                              '12-13 13:27:21.692  123  321 I Other: private'
            fi
        }
        adb() {
            [[ $1 == shell && $2 == -T && $# == 3 ]] || return 2
            bash -c "$3"
        }
        export -f adb logcat dumpsys
        source ./inspect_r46_sms.sh snapshot
        '''
        lines = subprocess.check_output(['bash', '-c', stub], text=True).splitlines()
        self.assertEqual(lines, ['13:27:21.688 slot=0 IMS_RECEIVED',
                                 '13:27:21.690 slot=1 IMS_RECEIVED'])

    def test_ims_and_carrier(self):
        self.assertEqual(filtered('''mHasSentConfigChange=[false, false]
    12:00:00 - opkey: null unloaded, return false
    [ImsServiceController: org.codeaurora.ims, slotToSubIdMap={0=-1, 1=-1}]
    Listener={slotId=0, subId=7, state=UNAVAILABLE, reason=IMS_SERVICE_DISCONNECTED}
    Listener={slotId=0, subId=7, state=UNAVAILABLE, hasFeatures=false}
'''), ['mHasSentConfigChange=[false, false]', 'carrier: OPKEY_MISSING',
       'slotToSubIdMap={0=-1, 1=-1}', 'Listener={slotId=0, subId=7, state=UNAVAILABLE,'])

    def test_delivery_metadata_only(self):
        self.assertEqual(filtered('''SmsManager for subId = 7
   GsmInboundSmsHandler:
   rec[0]: time=12-13 13:27:21.683 processed=IdleState org=IdleState dest=DeliveringState what=EVENT_NEW_SMS
   rec[1]: time=12-13 13:27:21.727 processed=DeliveringState org=DeliveringState dest=<null> what=EVENT_NEW_SMS sender=private
   rec[2]: time=12-13 13:27:22.129 processed=WaitingState org=WaitingState dest=DeliveringState what=EVENT_BROADCAST_COMPLETE body=private
SmsManager for subId = 8
   CdmaInboundSmsHandler:
'''), ['subId=7 GsmInboundSmsHandler:', 'subId=7 GsmInboundSmsHandler: 13:27:21.727 what=EVENT_NEW_SMS',
       'subId=7 GsmInboundSmsHandler: 13:27:22.129 what=EVENT_BROADCAST_COMPLETE', 'subId=8 CdmaInboundSmsHandler:'])

    def test_radio(self):
        self.assertEqual(filtered('''12-13 13:27:21.683  123  321 D RILJ: UNSOL_RESPONSE_NEW_SMS_STATUS_REPORT [PHONE1]
12-13 13:27:21.688  123  321 D RILJ: UNSOL_RESPONSE_NEW_SMS private [PHONE0]
12-13 13:27:21.689  123  321 I ImsSmsImpl: onSmsReceived:: token:123456 incomingSms:private
'''), ['13:27:21.688 slot=0 UNSOL_RESPONSE_NEW_SMS', '13:27:21.689 slot=? onSmsReceived:: token:'])

    def test_ims_dispatcher_tags(self):
        self.assertEqual(filtered('''12-13 13:27:21.688  123  321 I ImsSmsDispatcher [0]: SMS received pdu size=144
12-13 13:27:21.689  123  321 D ImsSmsDispatcher [0]: SMS handled result: 1
12-13 13:27:22.001  123  321 I ImsSmsDispatcher [1]: SMS received pdu size=private
12-13 13:27:22.002  123  321 W ImsSmsDispatcher [1]: SMS Received with a PDU that could not be parsed.
12-13 13:27:22.003  123  321 E ImsSmsDispatcher [?]: Failed to acknowledgeSms(). Error: private
12-13 13:27:22.004  123  321 I ImsSmsDispatcher [2]: SMS received pdu size=private
'''), ['13:27:21.688 slot=0 IMS_RECEIVED', '13:27:21.689 slot=0 IMS_HANDLED',
       '13:27:22.001 slot=1 IMS_RECEIVED', '13:27:22.002 slot=1 IMS_PARSE_FAILED',
       '13:27:22.003 slot=? IMS_ACK_FAILED'])

    def test_carrier_policy_stages(self):
        self.assertEqual(filtered('''12-13 13:27:21.688  123  321 I HwCarrierConfigCardManager: [0] recordFlag check fail, recordFlag=0x5
12-13 13:27:21.689  123  321 I HwCarrierConfigCardManager: [0]querySimMatchRule return null, query later!
12-13 13:27:21.690  123  321 I HwCarrierConfigCardManager: [1]updateIccid iccid=private
12-13 13:27:21.691  123  321 I HwCarrierConfigCardManager: [1]sent request special files!
12-13 13:27:21.692  123  321 I HwCarrierConfigCardManager: [1]updateSimFileInfo to policy simInfo=private
12-13 13:27:21.693  123  321 I HwCarrierConfigCardManager: [2]updateSimFileInfo to policy simInfo=private
'''), ['13:27:21.688 slot=0 RECORDS_PENDING missing_flags=ICCID', '13:27:21.689 slot=0 RULE_MISSING',
       '13:27:21.690 slot=1 ICCID_UPDATE', '13:27:21.691 slot=1 SPECIAL_REQUEST',
       '13:27:21.692 slot=1 POLICY_ATTEMPT'])

    def test_location_per_provider(self):
        self.assertEqual(filtered('''    fused provider:
      connected=true
    network provider:
      enabled=false
      target service=1000/com.hihonor.lbs/private
      connected=false
      last location=private
    gps provider:
      enabled=true
    android.permission.ACCESS_COARSE_LOCATION: granted=true, flags=[private]
'''), ['fused connected=true', 'network enabled=false', 'network com.hihonor.lbs',
       'network connected=false', 'gps enabled=true', 'ACCESS_COARSE_LOCATION: granted=true'])

    def test_provider_boundaries(self):
        self.assertEqual(filtered('''    network provider:
      user 0:
        last location=null
        enabled=false
      user 10:
        last location=Location[network private]
        enabled=true
      target service=null
      connected=false
    gps provider [mock]:
      enabled=true
    fused provider:
      last location=Location[fused private]
      connected=true
  Historical Aggregate Location Provider Data:
    connected=false
'''), ['network cached=false', 'network enabled=false', 'network target=none',
       'network connected=false', 'fused cached=true', 'fused connected=true'])

    def test_network_events_are_filtered(self):
        self.assertEqual(filtered('''E/ServiceWatcher( 132): [network] 1000/com.hihonor.lbs/.private@2 has null binding
I/ServiceWatcher( 132): [network] connected to {com.qualcomm.location/.private}
I/ServiceWatcher( 132): [fused] connected to {com.qualcomm.location/.private}
I/ServiceWatcher( 132): [network] connected to {com.hihonor.lbs.other/.private}
E/ServiceWatcher( 132): [network] 10100/com.qualcomm.location/.private@1 bind failed
E/Weather( 200): gps locate time out private
D/Weather( 200): notifyLocateSuccess provider = network private
I/ServiceWatcher( 132): [network] chose new implementation null
'''), ['network com.hihonor.lbs NULL_BINDING', 'network com.qualcomm.location CONNECTED',
       'network com.qualcomm.location BIND_FAILED', 'weather gps TIMEOUT',
       'weather network LOCATION_RECEIVED', 'network NO_SERVICE'])

    def test_weather_os_delivery(self):
        self.assertEqual(filtered('''  Event Log:
    12-15 09:00:00.000: gps provider +registration 10123/com.hihonor.android.totemweather[private]/AA11FF42 -> Request[private]
    12-15 09:00:00.001: gps provider client 10123/com.hihonor.android.totemweather -> unpermitted
    12-15 09:00:00.002: gps provider client 10123/com.hihonor.android.totemweather -> permitted
    12-15 09:00:00.003: gps provider delivered location[1] to 10123/com.hihonor.android.totemweather/AA11FF42
    12-15 09:00:00.004: network provider delivered location[0] to 10123/com.hihonor.android.totemweather
    12-15 09:00:00.005: gps provider -registration 10123/com.hihonor.android.totemweather
    12-15 09:00:00.006: passive provider +registration 10123/com.hihonor.android.totemweather -> Request[private]
'''), ['weather gps REGISTERED', 'weather gps UNPERMITTED', 'weather gps PERMITTED',
       'weather gps DELIVERED', 'weather network EMPTY_RESULT', 'weather gps UNREGISTERED',
       'weather passive REGISTERED'])

    def test_weather_event_boundaries(self):
        event = '    12-15 09:00:00.000: gps provider delivered location[1] to '
        pkg = '10123/com.hihonor.android.totemweather'
        self.assertEqual(filtered(event + pkg), [])
        for suffix in [pkg + '.test', pkg + '/AA11FF42 private', '10' + pkg, 'other ' + pkg,
                       pkg + '[private]/11', pkg + '[private] extra', '1000/other[' + pkg + ']']:
            with self.subTest(suffix=suffix):
                self.assertEqual(filtered('  Event Log:\n' + event + suffix), [])
        self.assertEqual(filtered('  Event Log:\n  Location Freeze Proc:\n' + event + pkg), [])

    def test_weather_gps_policy_and_engine(self):
        self.assertEqual(filtered('''    gps provider:
      mStarted=true   (changed +12s ago)
      mBatchingStarted=false
    network provider:
      mStarted=true   (changed +1s ago)
    gps provider [mock]:
      mStarted=true   (changed +123ms ago)
  Location Freeze Proc:
 type =6
   com.hihonor.android.totemweather
 type =5
   com.hihonor.android.totemweather.other
   com.hihonor.android.totemweather
 type =15
   com.hihonor.android.totemweather
'''), ['gps engine=started', 'weather GPS_TO_NETWORK_LIST'])

    def test_weather_routing_separate_from_policy_snapshot(self):
        data = """I/HwLocationManagerService(  22): packageName:com.hihonor.android.totemweather is change gps provider to network
I/HwLocationManagerService(  22): packageName:com.hihonor.android.totemweather.extra is change gps provider to network
I/HwLocationManagerService(  22): initializeLockedExNlp networkManager is null
I/HwLocationManagerService(  22): initializeLockedExNlp retry to get identity after 15 s
I/HwLocationManagerService(  22): checkAndSwitchNlpWhenInit mRetryCount reach max count
I/LocationManagerService( 22): request ff03 network Request[private] from com.hihonor.android.totemweather, attributionTag:private
I/LocationManagerService( 22): request ff03 gps Request[private] from com.hihonor.android.totemweather, attributionTag:null
I/LocationManagerService( 22): request ff03 gps Request[private] from com.hihonor.android.totemweather.other, attributionTag:null
I/Other( 22): request ff03 network Request[private] from com.hihonor.android.totemweather, attributionTag:private
"""
        self.assertEqual(filtered(data), ['weather GPS_REDIRECTED_TO_NETWORK', 'network NO_MANAGER',
                         'network WAITING_FOR_IDENTITY', 'network IDENTITY_RETRIES_EXHAUSTED',
                         'weather network ROUTED', 'weather gps ROUTED'])

    def test_weather_request_stages(self):
        self.assertEqual(filtered('''W/TotemWeather_17.1.7.258( 123): LocationUtils: SECRET_BASIC_AGREE, do not request location updates
W/TotemWeather_17.1.7.258( 123): LocationUtils: requestLocationUpdates network is not available
I/TotemWeather_17.1.7.258( 123): HwLocationManager: onLocationChanged:gps
I/TotemWeather_17.1.7.258( 123): HwLocationManager: onLocationChanged:network
I/TotemWeather_17.1.7.258( 123): HwLocationManager: onLocationChanged:gpsExtra
I/TotemWeather_17.1.7.258( 123): WeatherRequestCachePool: onLocationFail errorNo=1, provider=gps, errorCode=3
I/TotemWeather_17.1.7.258( 123): WeatherRequestCachePool: onLocationFail errorNo=1, provider=network, errorCode=30
I/TotemWeather_17.1.7.258( 123): WeatherRequestCachePool: locate fail, use the old citycode to request weather private
I/TotemWeather_17.1.7.258( 123): LocationUtils: gps provider disable
I/OtherApp( 123): LocationUtils: SECRET_BASIC_AGREE, do not request location updates
'''), ['weather BASIC_SERVICE', 'weather NO_INTERNET_CAPABILITY',
       'weather gps CALLBACK', 'weather network CALLBACK', 'weather gps TIMEOUT',
       'weather OLD_CITY_FALLBACK'])

    def test_weather_cache_task_and_city(self):
        self.assertEqual(filtered('''I/TotemWeather_17.1.7.258( 42): WeatherRequestCachePool: taskInfo need locate
I/TotemWeather_17.1.7.258( 42): HwLocationManager: cache location is fresh,do not need locate now
I/TotemWeather_17.1.7.258( 42): HwLocationManager: lastKnowLocation, provider = network
I/TotemWeather_17.1.7.258( 42): WeatherRequestCachePool: use last location
I/TotemWeather_17.1.7.258( 42): WeatherRequestCachePool: onLocationSuccess = passive
I/TotemWeather_17.1.7.258( 42): WeatherRequestCachePool: handleTaskImpl->location city code is null
I/TotemWeather_17.1.7.258( 42): WeatherRequestCachePool: handleTaskImpl->WeatherTaskConnectTimeOut:
I/TotemWeather_17.1.7.258( 42): WeatherRequestCachePool: handleTaskImpl->WeatherTaskConnectFail:
I/TotemWeather_17.1.7.258( 42): WeatherRequestCachePool: handleTaskImpl->WeatherTaskParseException:
I/TotemWeather_17.1.7.258( 42): WeatherRequestCachePool: network is not available, handleTask return null
I/Other( 42): WeatherRequestCachePool: use last location
I/TotemWeather_17.1.7.258( 42): WeatherRequestCachePool: onLocationSuccess = passive private
'''), ['weather LOCATION_REQUIRED', 'weather APP_CACHE_HIT', 'weather network SYSTEM_CACHE_HIT',
       'weather LAST_LOCATION_FALLBACK', 'weather passive TASK_LOCATION_READY', 'weather CITY_CODE_MISSING',
       'weather FETCH_TIMEOUT', 'weather FETCH_FAILED', 'weather FETCH_PARSE_FAILED', 'weather FETCH_OFFLINE'])

    def test_weather_registration_failed_and_disabled(self):
        self.assertEqual(filtered('''I/TotemWeather_17.1.7.258( 42): LocationUtils: requestLocationUpdates, gps, 0, 0.0
I/TotemWeather_17.1.7.258( 42): LocationUtils: requestLocationUpdates, passive, 120000, 0.0
I/TotemWeather_17.1.7.258( 42): LocationUtils: requestLocationUpdates, gps.private, 0, 0.0
I/TotemWeather_17.1.7.258( 42): LocationUtils: requestLocationUpdates = private
I/TotemWeather_17.1.7.258( 42): LocationUtils: curent has no coarse location permission and fine location,do not register passiveLocation listener
I/TotemWeather_17.1.7.258( 42): HwLocationManager:gps is disable
I/TotemWeather_17.1.7.258( 42): WeatherRequestCachePool: onLocationFail errorNo=2, provider=network, errorCode=1
I/TotemWeather_17.1.7.258( 42): WeatherRequestCachePool: onLocationFail errorNo=1, provider=gps, errorCode=2
I/TotemWeather_17.1.7.258( 42): WeatherRequestCachePool: onLocationFail errorNo=1, provider=network, errorCode=4
I/TotemWeather_17.1.7.258( 42): WeatherRequestCachePool: onLocationFail errorNo=1, provider=network, errorCode=40
'''), ['weather gps REQUEST_ATTEMPT', 'weather passive REQUEST_ATTEMPT',
       'weather REGISTRATION_SECURITY_EXCEPTION', 'weather REGISTRATION_PERMISSION_REJECTED',
       'weather gps APP_MARKED_DISABLED', 'weather network PROVIDER_DISABLED',
       'weather gps PERMISSION_DENIED', 'weather network INVALID_RESULT'])

    def test_weather_appops_distinguishes_uid_and_package(self):
        stub = r'''
        dumpsys() { return 0; }
        logcat() { return 0; }
        cmd() {
            case "$*" in
                'location is-location-enabled --user 0') printf 'true\n' ;;
                'appops get --user 0 com.hihonor.android.totemweather COARSE_LOCATION')
                    printf '%s\n' 'No operations.' 'Default mode: allow' ;;
                'appops get --user 0 com.hihonor.android.totemweather FINE_LOCATION')
                    printf '%s\n' 'Uid mode: FINE_LOCATION: foreground' 'FINE_LOCATION: allow; time=private' \
                        'FINE_LOCATION: allowprivate' 'FINE_LOCATION: ignore,private' 'OTHER: allow' ;;
                *) return 2 ;;
            esac
        }
        adb() {
            [[ $1 == shell && $2 == -T && $# == 3 ]] || return 2
            bash -c "$3"
        }
        export -f adb logcat dumpsys cmd
        source ./inspect_r46_sms.sh weather
        '''
        self.assertEqual(subprocess.check_output(['bash', '-c', stub], text=True).splitlines(),
                         ['true', 'weather COARSE_LOCATION unknown', 'weather FINE_LOCATION uid foreground',
                          'weather FINE_LOCATION package allow'])

    def test_weather_user_zero_permissions(self):
        self.assertEqual(filtered('''    User 10: installed=true
        android.permission.ACCESS_FINE_LOCATION: granted=true, flags=[private]
    User 0: installed=true
        android.permission.ACCESS_FINE_LOCATION: granted=false, flags=[private]
    User 11: installed=true
        android.permission.ACCESS_COARSE_LOCATION: granted=true, flags=[private]
'''), ['ACCESS_FINE_LOCATION: granted=false'])

    def test_totem_weather_only(self):
        self.assertEqual(filtered('''I/TotemWeather_17.1.7.258( 123): HwLocationManager: network is failed
I/TotemWeather_17.1.7.258( 123): HwLocationManager: notifyLocateSuccess provider = gps
I/TotemWeather_17.1.7.258( 123): HwLocationManager: onLocationChanged:gps private
I/OtherApp( 111): TotemWeather network locate time out
I/OtherApp( 111): com.android.totemweather Weather notifyLocateSuccess provider = gps
'''), ['weather network FAILED', 'weather gps LOCATION_RECEIVED'])

    def test_qualcomm_network_location(self):
        self.assertEqual(filtered('''    network provider:
      target service=1000/com.qualcomm.location/.izatprovider.NetworkLocationService
      connected=true
      last location=private
      target service=1000/com.qualcomm.location.other/private
'''), ['network com.qualcomm.location', 'network connected=true'])

    def test_config_bundles_per_slot(self):
        self.assertEqual(filtered('''    mConfigFromDefaultApp : null
Phone Id = 0
    mConfigFromDefaultApp : null
    mConfigFromCarrierApp :
            secret = private
Phone Id = 1
    mConfigFromDefaultApp :
    mConfigFromCarrierApp : null
    mPersistentOverrideConfigs : null
    mConfigFromDefaultApp : null
Phone Id = 2
    mConfigFromDefaultApp : null
mHasSentConfigChange=[false, true]
mFromSystemUnlocked=[true, false]
mNeedNotifyCallback=[true, true]
mNeedNotifyCallback=[true, true] extra
'''), ['slot=0 default_bundle=absent', 'slot=0 carrier_bundle=present',
       'slot=1 default_bundle=present', 'slot=1 carrier_bundle=absent',
       'mHasSentConfigChange=[false, true]', 'mFromSystemUnlocked=[true, false]',
       'mNeedNotifyCallback=[true, true]'])

    def test_config_ims_sparse_maps(self):
        prefix = '    [ImsServiceController: componentName=ComponentInfo{org.codeaurora.ims/.Service}, boundUser=private, '
        for mapping in ('{}', '{1=12}', '{0=-1}', '{0=7, 1=-1}'):
            with self.subTest(mapping=mapping):
                line = prefix + 'slotToSubIdMap=' + mapping + ']'
                self.assertEqual(filtered(line), ['slotToSubIdMap=' + mapping])
                self.assertEqual(filtered(line.replace('ims/', 'ims.fake/')), [])
                self.assertEqual(filtered(line + ' private'), [])
        self.assertEqual(filtered(prefix + 'slotToSubIdMap={2=0}]'), [])

    def test_config_snapshot_events(self):
        stub = r'''
        dumpsys() { return 0; }
        logcat() {
            while [[ $# -gt 0 && $1 != -e ]]; do shift; done
            [[ $# -ge 2 ]] || return 2
            printf '%s\n' '12-14 08:04:00.001  11  12 D CarrierConfigLoader: Broadcast CARRIER_CONFIG_CHANGED for phone 0 simApplicationState 6' \
              '12-14 08:04:00.002  11  12 D CarrierConfigLoader: Broadcast CARRIER_CONFIG_CHANGED for phone 1 simApplicationState 10' \
              '12-14 08:04:00.003  11  12 I CarrierConfigLoader: Broadcast CARRIER_CONFIG_CHANGED for phone 1' \
              '12-14 08:04:00.004  11  12 D CarrierConfigLoader: System unlocked' \
              '12-14 08:04:00.005  11  12 I CarrierConfigLoader: Broadcast CARRIER_CONFIG_CHANGED for phone 1 private' \
              '12-14 08:04:00.006  11  12 I Other: Broadcast CARRIER_CONFIG_CHANGED for phone 1' | grep -E "$2"
        }
        adb() { bash -c "$3"; }
        export -f adb logcat dumpsys
        source ./inspect_r46_sms.sh snapshot
        '''
        self.assertEqual(subprocess.check_output(['bash', '-c', stub], text=True).splitlines(),
                         ['08:04:00.001 slot=0 CONFIG_SIM_NOT_READY', '08:04:00.002 slot=1 CONFIG_SIM_ELIGIBLE',
                          '08:04:00.003 slot=1 CONFIG_BROADCAST_ATTEMPT', '08:04:00.004 CONFIG_BOOT_RECHECK'])
