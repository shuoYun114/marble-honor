# 在手机端过滤 dumpsys 和 logcat，只输出白名单字段。订阅号不是卡槽号。
# 必填低三位对应 MCCMNC、ICCID、IMSI。避免依赖手机 awk 没有的位运算扩展。
function missing_flags(text,    bits, names) {
    bits = (index("0123456789abcdef", substr(text, length(text))) - 1) % 8
    names = ""
    if (bits % 2 == 0) names = "MCCMNC,"
    if (int(bits / 2) % 2 == 0) names = names "ICCID,"
    if (bits < 4) names = names "IMSI,"
    sub(/,$/, "", names)
    return names
}
function emit_vendor() {
    if (in_slot) print "slot=" vendor_slot,"sim_record=" sim_record,"carrier_record=" carrier_record
    in_slot = 0
}
vendor {
    if (/^ *Slot Id = /) {
        emit_vendor()
        if (/^ *Slot Id = [01] *$/) {
            in_slot = 1
            vendor_slot = $4
            sim_record = carrier_record = "unknown"
        }
    } else if (in_slot) {
        if (/^ *CarrierInfo: no carrier info *$/) carrier_record = "absent"
        else if (/^ *CarrierInfo = [^ ]/) carrier_record = "present"
        else if (/^ *SimFileInfo:no sim card *$/) sim_record = "absent"
        else if (/^ *SimFileInfo = [^ ]/) sim_record = "present"
        else if (/^ *Config Values *:/) emit_vendor()
    }
    next
}
END { if (vendor) emit_vendor() }

op != "" {
    scope = sub(/^Uid mode: /, "") ? "uid" : "package"
    if ($1 != op ":") next
    sub(/;.*/, "")
    if (NF == 2 && $2 ~ /^(allow|ignore|deny|foreground|default)$/) {
        print "weather",op,scope,$2
        found = 1
    }
    next
}
END {
    if (op != "" && !found) print "weather",op,"unknown"
}
# 系统的位置事件记录。只识别用户 0 天气进程，不回传 UID、时间、归因标签或请求详情。
/^ *Event Log: *$/ {provider = ""; location_events = 1; freeze_list = 0; next}
/^ *Location Freeze Proc: *$/ {provider = ""; location_events = 0; freeze_list = 1; redirect = 0; next}
freeze_list && /^ *type =/ {redirect = ($0 ~ /^ *type =5 *$/); next}
freeze_list && redirect && /^ +com\.hihonor\.android\.totemweather *$/ {print "weather GPS_TO_NETWORK_LIST"; next}
location_events && /^ *[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}: / {
    if ($3 !~ /^(gps|network|passive|fused)$/ || $4 != "provider") next
    identity = "[1-9][0-9]{0,4}/com[.]hihonor[.]android[.]totemweather(\\[[^][[:space:]]*\\])?(/[a-fA-F0-9]{8})?"
    message = $0
    sub(/^ *[^ ]+ [^ ]+ [^ ]+ provider /, "", message)
    if (message ~ ("^[+]registration " identity " -> Request\\[")) print "weather",$3,"REGISTERED"
    else if (message ~ ("^-registration " identity "$")) print "weather",$3,"UNREGISTERED"
    else if (message ~ ("^client " identity " -> (permitted|unpermitted)$")) print "weather",$3,($NF == "permitted" ? "PERMITTED" : "UNPERMITTED")
    else if (message ~ ("^delivered location\\[[0-9]+\\] to " identity "$")) print "weather",$3,($6 == "location[0]" ? "EMPTY_RESULT" : "DELIVERED")
    next
}
provider == "gps" && /^ *mStarted=(true|false) +\(changed / {print "gps",($1 == "mStarted=true" ? "engine=started" : "engine=stopped"); next}
/^ *[^ ]+ provider( \[mock\])?: *$/ {
    provider = ($2 == "provider:" && $1 ~ /^(network|fused|gps|passive)$/) ? $1 : ""
    other_user = 0
    next
}
provider != "" && /^ *user [0-9]+: *$/ {other_user = ($2 != "0:"); next}
/^ *(Historical Aggregate Location Provider Data|Event Log|Geofences|GNSS Manager): *$/ {provider = ""; next}
provider != "" && other_user && /^ *(enabled|last location)=/ {next}
provider != "" && /^ *last location=null *$/ {print provider,"cached=false"; next}
provider != "" && /^ *last location=Location\[/ {print provider,"cached=true"; next}
provider != "" && /^ *target service=null *$/ {print provider,"target=none"; next}
provider != "" && /^ *(allowed|enabled|connected)=(true|false) *$/ {print provider,$1; next}
provider != "" && /^ *target service=[0-9]+\/com\.(hihonor\.lbs|qualcomm\.location|google\.android\.gms)(\/|$)/ {
    split($2,parts,"/")
    print provider,parts[2]
    next
}
# 只认 ServiceWatcher 的 network 消息。实际服务名、UID 及附加字段不输出。
/^[VDIWEF]\/ServiceWatcher *\( *[0-9]+\): \[network\] / {
    text = $0
    sub(/^[^:]+: \[network\] /, "", text)
    if (text == "chose new implementation null") {print "network NO_SERVICE"; next}
    if (text == "unexpected bind failure - retrying later") {print "network BIND_RETRY"; next}
    component = "com[.](hihonor[.]lbs|qualcomm[.]location|google[.]android[.]gms)/[.A-Za-z0-9_$]+"
    service = "[0-9]+/" component "(@-?[0-9]+)?"
    event = ""
    if (text ~ ("^" service " has null binding$")) event = "NULL_BINDING"
    else if (text ~ ("^" service " bind failed$")) event = "BIND_FAILED"
    else if (text ~ ("^connected to [{]" component "[}]$")) event = "CONNECTED"
    else if (text ~ ("^disconnected from " service "$")) event = "DISCONNECTED"
    else if (text ~ ("^" service " died$")) event = "BINDING_DIED"
    else if (text ~ ("^error running operation on " service "$")) event = "OPERATION_FAILED"
    else if (text ~ ("^Service disconnected too many times, set as unstable : " service "$")) event = "UNSTABLE"
    if (event != "" && match(text, /[\/{]com\.(hihonor\.lbs|qualcomm\.location|google\.android\.gms)\//))
        print "network",substr(text,RSTART+1,RLENGTH-2),event
    next
}
# 列表是策略快照。只有明确的框架改写日志才能说明发生过 GPS 转网络。
/^[VDIWEF]\/HwLocationManagerService *\( *[0-9]+\): / {
    if (/\): packageName:com\.hihonor\.android\.totemweather is change gps provider to network *$/)
        print "weather GPS_REDIRECTED_TO_NETWORK"
    else if (/\): initializeLockedExNlp networkManager is null *$/) print "network NO_MANAGER"
    else if (/\): initializeLockedExNlp retry to get identity after 15 s *$/) print "network WAITING_FOR_IDENTITY"
    else if (/\): checkAndSwitchNlpWhenInit mRetryCount reach max count *$/) print "network IDENTITY_RETRIES_EXHAUSTED"
    next
}
/^[VDIWEF]\/LocationManagerService *\( *[0-9]+\): / {
    if (/\): request [a-fA-F0-9]+ (network|gps|passive) Request\[.*\] from com\.hihonor\.android\.totemweather, attributionTag:/) {
        if (match($0, / (network|gps|passive) Request\[/))
            print "weather",substr($0,RSTART+1,RLENGTH-length("  Request[")),"ROUTED"
    }
    next
}
/^[VDIWEF]\/(TotemWeather_[0-9.]+|Weather) *\(/ {
    # 按原应用的日志区分请求、缓存和取城阶段，不输出城市、坐标、异常原文或请求参数。
    if (/HwLocationManager: *cache location is fresh,do not need locate now *$/) {
        print "weather APP_CACHE_HIT"
    } else if (/HwLocationManager: *lastKnowLocation, provider = (network|gps) *$/) {
        print "weather",$NF,"SYSTEM_CACHE_HIT"
    } else if (/WeatherRequestCachePool: *use last location *$/) {
        print "weather LAST_LOCATION_FALLBACK"
    } else if (/WeatherRequestCachePool: *handleTaskImpl->location city code is null *$/) {
        print "weather CITY_CODE_MISSING"
    } else if (/WeatherRequestCachePool: *taskInfo need locate *$/) {
        print "weather LOCATION_REQUIRED"
    } else if (/WeatherRequestCachePool: *onLocationSuccess = (network|gps|passive) *$/) {
        print "weather",$NF,"TASK_LOCATION_READY"
    } else if (/WeatherRequestCachePool: *network is not available, handleTask return null *$/) {
        print "weather FETCH_OFFLINE"
    } else if (/WeatherRequestCachePool: *handleTaskImpl->WeatherTaskConnectTimeOut: *$/) {
        print "weather FETCH_TIMEOUT"
    } else if (/WeatherRequestCachePool: *handleTaskImpl->WeatherTaskConnectFail: *$/) {
        print "weather FETCH_FAILED"
    } else if (/WeatherRequestCachePool: *handleTaskImpl->WeatherTaskParseException: *$/) {
        print "weather FETCH_PARSE_FAILED"
    } else if (/LocationUtils: *requestLocationUpdates, (gps|network|passive), [0-9]+, 0[.]0 *$/) {
        source = $(NF-2)
        sub(/,$/, "", source)
        print "weather",source,"REQUEST_ATTEMPT"
    } else if (/LocationUtils: *curent has no coarse location permission and fine location,do not register passiveLocation listener *$/) {
        print "weather REGISTRATION_PERMISSION_REJECTED"
    } else if (/LocationUtils: *requestLocationUpdates = /) {
        print "weather REGISTRATION_SECURITY_EXCEPTION"
    } else if (/HwLocationManager: *(gps|network) is disable *$/) {
        print "weather",($0 ~ /gps is disable *$/ ? "gps" : "network"),"APP_MARKED_DISABLED"
    } else if (/WeatherRequestCachePool: *onLocationFail errorNo=[12], provider=(gps|network), errorCode=[124] *$/) {
        source = ($0 ~ /provider=gps, errorCode=[124] *$/ ? "gps" : "network")
        reason = ($NF == "errorCode=1" ? "PROVIDER_DISABLED" : ($NF == "errorCode=2" ? "PERMISSION_DENIED" : "INVALID_RESULT"))
        print "weather",source,reason
    } else if (/LocationUtils: *SECRET_BASIC_AGREE, do not request location updates *$/) {
        print "weather BASIC_SERVICE"
    } else if (/LocationUtils: *requestLocationUpdates network is not available *$/) {
        print "weather NO_INTERNET_CAPABILITY"
    } else if (/WeatherRequestCachePool: *locate fail, use the old citycode to request weather( |$)/) {
        print "weather OLD_CITY_FALLBACK"
    } else if (/HwLocationManager: *onLocationChanged:(gps|network|passive) *$/) {
        fields = split($NF,callback,":")
        print "weather",callback[fields],"CALLBACK"
    } else if (/WeatherRequestCachePool: *onLocationFail errorNo=1, provider=(gps|network), errorCode=3 *$/) {
        print "weather",($0 ~ /provider=gps,/ ? "gps" : "network"),"TIMEOUT"
    } else if (match($0, /(gps|network) locate time out/)) {
        print "weather",substr($0,RSTART,RLENGTH-length(" locate time out")),"TIMEOUT"
    } else if (match($0, /notifyLocateSuccess provider = (network|gps|passive)( |$)/)) {
        name = substr($0,RSTART,RLENGTH)
        sub(/^.*= /,"",name)
        sub(/ $/,"",name)
        print "weather",name,"LOCATION_RECEIVED"
    } else if (match($0, /(gps|network) is failed/)) {
        print "weather",substr($0,RSTART,RLENGTH-length(" is failed")),"FAILED"
    }
    next
}
/^ *User [0-9]+:/ {other_package_user = ($2 != "0:"); next}
/^ *android\.permission\.ACCESS_(FINE|COARSE|BACKGROUND)_LOCATION: granted=(true|false)(,|$)/ {
    if (other_package_user) next
    match($0,/ACCESS_[A-Z_]+: granted=(true|false)/)
    print substr($0,RSTART,RLENGTH)
    next
}
/NLP not supported on non hn phone/ {print "network: UNSUPPORTED_MANUFACTURER"; next}
/NLPService onBind exception/ {print "network: BIND_EXCEPTION"; next}
/start new HnNLPService/ {print "network: START_PROVIDER"; next}
# 配置快照只取每个槽位两个 Bundle 的存在状态。空 Bundle 也可能只是加载失败后的占位。
/^ *Phone Id =/ {
    config_slot = ($0 ~ /^ *Phone Id = [01] *$/) ? $4 : ""
    next
}
/^ *m(NoSimConfig|NumPhones|PersistentOverrideConfigs|OverrideConfigs)[ :=]/ {config_slot = ""; next}
config_slot != "" && /^ *mConfigFrom(Default|Carrier)App : *(null *)?$/ {
    kind = ($1 == "mConfigFromDefaultApp" ? "default_bundle" : "carrier_bundle")
    print "slot=" config_slot, kind "=" ($3 == "null" ? "absent" : "present")
    next
}
/^mHasSentConfigChange=\[(true|false), (true|false)\]$/ {print; next}
/^m(FromSystemUnlocked|NeedNotifyCallback)=\[(true|false), (true|false)\]$/ {print; next}
/ - opkey: null unloaded, return false$/ {print "carrier: OPKEY_MISSING"; next}
/^ *\[ImsServiceController: (org[.]codeaurora[.]ims,|componentName=ComponentInfo\{org[.]codeaurora[.]ims\/[^{} ]+\},) / {
    if (match($0, /slotToSubIdMap=\{(0=-?[0-9]+(, 1=-?[0-9]+)?|1=-?[0-9]+)?\}\] *$/)) {
        mapping = substr($0,RSTART,RLENGTH)
        sub(/\] *$/, "", mapping)
        print mapping
    }
    next
}
/^ *Listener=\{slotId=[01], subId=-?[0-9]+, state=(UNAVAILABLE|READY|AVAILABLE),/ {
    if ($0 !~ /hasFeatures=/) print $1,$2,substr($3,1,index($3,","))
    next
}
/^ *SmsManager for subId = / {
    sid = ($5 ~ /^[0-9]+$/) ? $5 : ""
    handler = ""
    next
}
/^ *(Gsm|Cdma)InboundSmsHandler: *$/ {
    handler = $1
    if (sid != "") print "subId=" sid,handler
    next
}
/^ *rec\[[0-9]+\]: time=/ && sid != "" && handler != "" {
    # IdleState 会推迟同一事件，避免误报为多条来信。
    if ($4 == "processed=IdleState" || $4 == "processed=WaitingState" && $7 != "what=EVENT_BROADCAST_COMPLETE") next
    if ($3 ~ /^[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}$/ && $7 ~ /^what=EVENT_(NEW_SMS|INJECT_SMS|BROADCAST_SMS|BROADCAST_COMPLETE)$/)
        print "subId=" sid,handler,$3,$7
    next
}
/^[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3} / {
    text = $0
    if (!sub(/^[^ ]+ +[^ ]+ +[0-9]+ +[0-9]+ +[VDIWEF] +[^ ]+ +/, "", text)) next
    event = ""
    if ($6 == "CarrierConfigLoader:") {
        if (text ~ /^Broadcast CARRIER_CONFIG_CHANGED for phone [01] simApplicationState [0-9]+$/)
            print $2,"slot=" $11,($13 == 0 || $13 == 6 ? "CONFIG_SIM_NOT_READY" : "CONFIG_SIM_ELIGIBLE")
        else if (text ~ /^Broadcast CARRIER_CONFIG_CHANGED for phone [01]$/)
            print $2,"slot=" $11,"CONFIG_BROADCAST_ATTEMPT"
        else if (text == "System unlocked") print $2,"CONFIG_BOOT_RECHECK"
        next
    }
    # 启动和策略刷新都是全局事件，不能给它们猜一个卡槽。
    if ($6 == "ImsResolver:") {
        if ($5 == "I" && text == "Initializing cache.") {print $2,"IMS_INITIALIZING"; next}
        if (text ~ /^Received CCC for slot [01] and sim state [0-9]+, ignoring\.$/) {
            print $2,"slot=" $11,"CONFIG_IGNORED"
        } else if (text ~ /^Received Carrier Config Changed for SlotId: [01], SubId: (-1|[0-9]+), sim state: [0-9]+$/) {
            print $2,"slot=" substr($13,1,1),($15 == "-1," ? "CONFIG_NO_SUB" : "CONFIG_WITH_SUB")
        }
        next
    }
    if ($6 == "ImsServiceController:") {
        if (text ~ /^subId changed for slot: [01], (-[12]|[0-9]+) -> (-1|[0-9]+)$/) {
            print $2,"slot=" substr($11,1,1),($NF == "-1" ? "IMS_SUB_INVALID" : "IMS_SUB_MAPPED")
        }
        next
    }
    if ($6 == "HwCarrierConfigCardManager:") {
        if ($5 == "I" && text == "receive ACTION_CFG_UPDATE") {print $2,"CARRIER_RELOAD"; next}
        if (!sub(/^\[[01]\] */, "", text)) next
        slot = substr($7,2,1)
        if (text ~ /^recordFlag check fail, recordFlag=0x[1-7]?[0-9a-f]$/) {
            missing = missing_flags(text)
            if (missing != "") event = "RECORDS_PENDING missing_flags=" missing
        } else if (text == "querySimMatchRule return null, query later!") event = "RULE_MISSING"
        else if (text == "no need to call updateSimFileInfo") event = "NO_EXTRA_SUBMIT"
        else if (text == "HW_CARRIER_SERVICE_INITED") event = "SERVICE_INIT_RECHECK"
        else if (text == "HW_CARRIER_FILE_AFTER_LOADED") event = "AFTER_LOADED_RECHECK"
        else if (text ~ /^updateGImsi mccmnc=/) event = "GSM_IMSI_UPDATE"
        else if (text ~ /^updateGMCCMNC mccmnc=/) event = "GSM_MCCMNC_UPDATE"
        else if (text ~ /^updateCImsi mccmnc=/) event = "CDMA_IMSI_UPDATE"
        else if (text ~ /^updateIccid iccid=/) event = "ICCID_UPDATE"
        else if (text ~ /^sent request special files!/) event = "SPECIAL_REQUEST"
        else if (text ~ /^reportSpecialFileComplete *$/) event = "SPECIAL_DONE"
        else if (text ~ /^requestSpecialFile return fail!/) event = "SPECIAL_FAILED"
        else if (text ~ /^updateSimFileInfo to policy simInfo=/) event = "POLICY_ATTEMPT"
        if (event != "") print $2,"slot=" slot,event
        next
    }
    if ($6 !~ /^(RILJ|ImsSmsDispatcher|ImsSmsImpl|ImsSenderRxr|ImsRadioIndicationAidl|ImsService|ImsServiceSub|QImsService|GsmInboundSmsHandler|CdmaInboundSmsHandler):?$/) next
    slot = "?"
    if (match($0, /\[PHONE[01]\]$/)) slot = substr($0,RSTART+6,1)
    # Handler 的日志早于最终连接编号复核，只说明收到消息，不能据此认定已重置。
    if ($6 == "RILJ:" && $5 == "I" && slot != "?") {
        notice = text
        sub(/ \[PHONE[01]\]$/, "", notice)
        if (notice == "serviceDied") event = "HIDL_DEATH"
        else if (notice ~ /^handleMessage: EVENT_RADIO_PROXY_DEAD cookie = -?[0-9]+, service = RADIO, service cookie = -?[0-9]+$/) event = "HIDL_DEATH_MESSAGE"
        else if (notice ~ /^Service (DATA|MESSAGING|MODEM|NETWORK|SIM|VOICE|IMS) has died\.$/) event = "AIDL_DEATH"
        else if (notice ~ /^handleMessage: EVENT_AIDL_PROXY_DEAD cookie = -?[0-9]+, service = (DATA|MESSAGING|MODEM|NETWORK|SIM|VOICE|IMS), cookie = -?[0-9]+$/) event = "AIDL_DEATH_MESSAGE"
        else if (notice ~ /^Ignore stale EVENT_AIDL_PROXY_DEAD for service (DATA|MESSAGING|MODEM|NETWORK|SIM|VOICE|IMS)$/) event = "AIDL_DEATH_STALE"
    }
    # 66 只能说明返回了 INVALID_RESPONSE。禁止透传序号、原始数据或完整消息。
    if ($6 == "RILJ:" && $5 == "I" && slot != "?" &&
        text ~ /^\[([0-9]{4}|-[0-9]{3,4}|0-[0-9]{2}|00-[0-9])\]< SIM_IO error 66 \[PHONE[01]\]$/) {
        print $2,"slot=" slot,"SIM_IO_INVALID_RESPONSE"
        next
    }
    # 查询和注册异常共用日志，不能单凭此事件认定回调丢失。只输出已知卡槽和固定分类。
    if ($6 == "RILJ:" && $5 == "E" && slot != "?" && sub(/ \[PHONE[01]\]$/, "", text)) {
        if (text == "RadioProxy getService/setResponseFunctions failed.") event = "RADIO_PROXY_FAILED"
        else if (text ~ /^ServiceProxy getService\/setResponseFunctions: .+$/) event = "RADIO_SERVICE_FAILED"
        else if (text == "getRadioProxy: mRadioProxy == null") event = "RADIO_PROXY_EMPTY"
        else if (text == "getRadioServiceProxy: serviceProxy == null") event = "RADIO_SERVICE_EMPTY"
    }
    if ($6 == "ImsSmsDispatcher" && sub(/^\[[01?]\]: +/, "", text)) {
        slot = substr($7,2,1)
        if (text ~ /^SMS received pdu size=/) event = "IMS_RECEIVED"
        else if (text ~ /^SMS handled result: /) event = "IMS_HANDLED"
        else if (text ~ /^SMS Received with a PDU that could not be parsed\./) event = "IMS_PARSE_FAILED"
        else if (text ~ /^Failed to acknowledgeSms\(\)\./) event = "IMS_ACK_FAILED"
        else if (text == "ImsManager: connection ready.") event = "IMS_CONNECTOR_READY"
        else if (text ~ /^ImsManager: connection unavailable, reason=[0-9]+$/) event = "IMS_CONNECTOR_UNAVAILABLE"
    }
    sub(/^\[UNSL\]< +/, "", text)
    if (match(text, /^(UNSOL_RESPONSE_(CDMA_)?NEW_SMS|UNSOL_INCOMING_IMS_SMS)( |$)/)) {
        event = substr(text,1,RLENGTH)
        sub(/ $/, "", event)
    } else if (match(text, /^(onIncomingSms\(\)|onSmsReceived: Ex:|onSmsReceived:: token:|isFrameworkRead=false)/)) {
        event = substr(text,1,RLENGTH)
    }
    if (event != "") {
        print $2,"slot=" slot,event
        fflush()
    }
}
