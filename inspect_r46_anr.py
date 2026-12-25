"""离线统计完整的 ActivityManager ANR，关联 Nearby 同一进程周期的 Binder 快照。"""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re


NEARBY = 'com.hihonor.nearby'
SECURITY = 'com.hihonor.securityserver'
NFC = 'com.android.nfc'
SCREEN_RECEIVER = NEARBY + '/com.hihonor.hwddmp.broadcast.BroadcastReceiverManager$1'
HEADER = re.compile(r'^\d\d-\d\d \S+\s+(\d+)\s+(\d+) [A-Z] (ActivityManager|AppEyeBinderBlock)\s*: (.*)')
START = re.compile(r'Start proc (\d+):([^/ ]+)/')
TRANSACTION = re.compile(
    r'incoming transaction (\d+): \w+ from (\d+):(\d+) to (\d+):\d+ '
    r'code ([0-9a-fA-F]+) flags ([0-9a-fA-F]+) .*?size (\d+):(\d+)\b')


def reason_label(name, text):
    # 只分类 ANR 所在阶段，服务参数、Intent 数据及其它进程的原始原因均不输出。
    if name == NFC and re.match(r'Process ProcessRecord\{[^}]*:com\.android\.nfc/[^}]*\} failed to complete startup\b', text):
        return 'startup'
    if name == NEARBY:
        for service, label in [('devicemanager.service.CloudDeviceManagerService', 'cloud_device'),
                               ('duallink.service.DualLinkService', 'dual_link')]:
            prefix = 'executing service com.hihonor.nearby/com.hihonor.' + service
            if text.startswith(prefix) and text[len(prefix):len(prefix)+1] in ('', ',', ' '):
                return label
    if name in (NEARBY, SECURITY):
        action = re.match(r'Broadcast of Intent \{ act=android\.intent\.action\.SCREEN_(ON|OFF)(?: |$)', text)
        if action:
            return 'screen_' + action[1].lower()
    return 'other'


def inspect(lines):
    names = {}
    pending = {}
    calls = defaultdict(dict)
    counts = Counter()
    reasons = defaultdict(Counter)
    awaiting_reason = {}
    nearby = []
    for line in lines:
        match = HEADER.match(line)
        if not match:
            continue
        server, thread, tag, message = match.groups()
        key = server, thread
        if tag == 'AppEyeBinderBlock':
            tx = TRANSACTION.search(message)
            if tx:
                serial, src, tid, dst, code, flags, size, offsets = tx.groups()
                if (names.get((server, src)) == NEARBY and names.get((server, dst)) == SECURITY
                        and not int(flags, 16) & 1):
                    # 多份 ANR 快照可含同一笔事务。事务号和长度不能单独证明接口名。
                    calls[server, src][serial] = dict(target_pid=int(dst), main_thread=src == tid,
                                                      code=code, size=int(size), offsets=int(offsets))
            continue
        if start := START.match(message):
            pid, name = start.groups()
            names[server, pid] = name
            calls.pop((server, pid), None)
        elif message.startswith('ANR in '):
            pending.pop(key, None)
            awaiting_reason.pop(key, None)
            if match := re.match(r'ANR in ([^\s]+)', message):
                pending[key] = match[1]
        elif message.startswith('PID: ') and key in pending:
            name = pending.pop(key)
            pid = message[5:].strip()
            if not re.fullmatch(r'[0-9]{1,10}', pid):
                continue
            counts[name] += 1
            if name in (NEARBY, SECURITY, NFC):
                awaiting_reason[key] = name, None
                reasons[name]['missing'] += 1
            if name == NEARBY:
                observed = calls.pop((server, pid), {})
                row = dict(pid=int(pid), transactions=observed, phase='missing')
                nearby.append(row)
                awaiting_reason[key] = name, row
        elif message.startswith('Reason: ') and key in awaiting_reason:
            name, row = awaiting_reason.pop(key)
            reasons[name]['missing'] -= 1
            if not reasons[name]['missing']:
                del reasons[name]['missing']
            label = reason_label(name, message[8:])
            reasons[name][label] += 1
            if row is not None:
                row['phase'] = label
                if label in ('screen_on', 'screen_off'):
                    # 只统计明确点名的接收器。保留阶段统计，不能用包名或别的字段猜接收器。
                    intent = message[8:].partition('}')[0]
                    targets = [v for v in intent.split() if v.startswith('cmp=')]
                    row['receiver'] = ('hwddmp' if targets == ['cmp=' + SCREEN_RECEIVER] else 'unconfirmed')
    threads = defaultdict(Counter)
    for row in nearby:
        calls = row['transactions']
        thread = 'main_observed' if any(x['main_thread'] for x in calls.values()) else (
            'worker_only' if calls else 'no_observation')
        threads[row['phase']][thread] += 1
    return dict(anr=counts, phases=dict(reasons), nearby_threads=dict(threads),
                nearby_with_security_calls=sum(bool(x['transactions']) for x in nearby),
                nearby=nearby)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('logcat', type=Path)
    args = parser.parse_args()
    with args.logcat.open(encoding='utf-8', errors='replace') as lines:
        print(json.dumps(inspect(lines), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
