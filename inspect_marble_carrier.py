"""只读检查 system 镜像中的预装运营商规则，不推断运行时策略或 SIM 身份。"""

import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from xml.etree import ElementTree as ET

from r46_erofs import inventory
from stage_r50_system import WORK, read

IMAGE = WORK / 'r50-tree-trial/system.img'
MAPPING = 'cust/global/carrier/rule/xml/simInfo_mapping.xml'


def summarize(data):
    root = ET.fromstring(data)
    arrays = root.findall('dict/array[@key="carrier"]')
    if root.tag != 'config' or len(arrays) != 1 or not len(arrays[0]):
        raise ValueError('缺少唯一且非空的 carrier 数组')
    codes, domestic, domestic_default = set(), set(), set()
    paths = defaultdict(set)
    special = domestic_special = 0
    for index, row in enumerate(arrays[0], 1):
        fields = {item.get('key'): item.text or '' for item in row}
        if (row.tag != 'dict' or len(fields) != len(row) or
                any(item.tag != 'string' or not item.get('key') or len(item) for item in row)):
            raise ValueError(f'第 {index} 条规则的字段类型或键名异常')
        code = fields.get('mcc_mnc', '')
        rule = fields.get('rule_id', '0')
        if (not re.fullmatch('[0-9]{5,6}', code) or not fields.get('operator_key', '').strip() or
                not re.fullmatch(r'0[xX][0-9a-fA-F]+|0|[1-9][0-9]*', rule)):
            raise ValueError(f'第 {index} 条规则缺少有效的网络代码、运营商键或规则号')
        flags = int(rule, 0)
        codes.add(code)
        if code.startswith('460'):
            domestic.add(code)
            if 'rule_id' not in fields:
                domestic_default.add(code)
        if flags & 0x40:
            file_id = fields.get('match_file', '')
            path = fields.get('match_path', '')
            if (not re.fullmatch('0[xX][0-9a-fA-F]{4}', file_id) or
                    not re.fullmatch('0[xX](?:[0-9a-fA-F]{4})+', path)):
                raise ValueError(f'第 {index} 条特殊文件规则缺少有效路径或文件号')
            # 客户端按编号写入，服务端另比路径。两处均为 Java String.equals。
            paths[code, file_id].add(path)
            special += 1
            domestic_special += int(code.startswith('460'))
    return {'sha256': sha256(data).hexdigest(), 'rules': len(arrays[0]), 'networks': len(codes),
            'domestic_networks': len(domestic), 'domestic_defaults': len(domestic_default),
            'domestic_special_rules': domestic_special, 'special_rules': special,
            'special_groups': len(paths), 'path_conflicts': sum(len(p) > 1 for p in paths.values())}


def inspect(image):
    if [p for p in inventory(image) if Path(p).name == 'simInfo_mapping.xml'] != [MAPPING]:
        raise ValueError('预装规则文件缺失、路径改变或存在多份，需复核目录优先级')
    return summarize(read(image, MAPPING))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', type=Path, default=IMAGE)
    try:
        report = inspect(parser.parse_args().image)
    except (ValueError, ET.ParseError, OSError, subprocess.SubprocessError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))
    if report['path_conflicts']:
        raise SystemExit('同一网络下相同文件号匹配多条不同路径')
