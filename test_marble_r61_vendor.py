"""独立解析 4 分区全量 CIL，核验 r61 的声明及相对 r59 的具体冲突差集。"""
from collections import Counter, defaultdict
from functools import cache, reduce
from hashlib import sha256
from operator import and_, or_, xor
from pathlib import Path
import re
from unittest import TestCase

import marble_vendor_r61 as vendor
from stage_r50_system import read

ROOT = Path(__file__).resolve().parent
BASE = ROOT / 'linux-dsu/r59-connect'


def read_policy(part, rel):
    image = BASE / (part + '.img')
    if image.is_file():
        return read(image, rel)
    local = ROOT / '.r62-analysis'
    if rel == vendor.FACE_RC:
        return (local / 'facehal.rc').read_bytes()
    if rel.endswith('/plat_sepolicy_vers.txt'):
        return (local / 'cil/plat_sepolicy_vers.txt').read_bytes()
    return (local / 'cil' / part / rel).read_bytes()


def parse_sexp(text):
    stack = [[]]
    for match in re.finditer(r'"(?:[^"\\]|\\.)*"|;[^\n]*|[^\s();"]+|[()"]', text):
        token = match[0]
        if token.startswith(';'):
            continue
        if token == '"':
            raise ValueError('字符串未闭合')
        if token == '(':
            stack.append([])
        elif token == ')':
            if len(stack) == 1:
                raise ValueError('多余右括号')
            node = stack.pop()
            stack[-1].append(node)
        elif len(stack) == 1:
            raise ValueError('括号外的符号 ' + token)
        else:
            stack[-1].append(token)
    if len(stack) != 1:
        raise ValueError('括号未闭合')
    return stack[0]


@cache
def baseline(revised):
    vers = read_policy('vendor', 'etc/selinux/plat_sepolicy_vers.txt').decode().strip()
    sources = [
        ('system.img', 'system/etc/selinux/plat_sepolicy.cil'),
        ('system.img', f'system/etc/selinux/mapping/{vers}.cil'),
        ('system.img', f'system/etc/selinux/mapping/{vers}.compat.cil'),
        ('system_ext.img', 'etc/selinux/system_ext_sepolicy.cil'),
        ('system_ext.img', f'etc/selinux/mapping/{vers}.cil'),
        ('system_ext.img', f'etc/selinux/mapping/{vers}.compat.cil'),
        ('product.img', 'etc/selinux/product_sepolicy.cil'),
        ('product.img', f'etc/selinux/mapping/{vers}.cil'),
        ('vendor.img', 'etc/selinux/plat_pub_versioned.cil'),
        ('vendor.img', 'etc/selinux/vendor_sepolicy.cil'),
    ]
    rows = []
    for img, rel in sources:
        data = read_policy(Path(img).stem, rel)
        if revised and rel in vendor.TARGETS:
            # 用真实基线生成增量之前的文本，负向变体也能走到规则求交，成品摘要另行核对。
            data = vendor.restrict(data, rel)
        rows.extend((rel, i, e) for i, e in enumerate(parse_sexp(data.decode())))
    return rows


def evaluate(expr, lookup, universe):
    if isinstance(expr, str):
        return universe if expr == 'all' else lookup(expr)
    if not expr:
        return universe ^ universe
    op = expr[0]
    if op == 'not':
        if len(expr) != 2:
            raise ValueError('补集参数无效')
        return universe ^ evaluate(expr[1], lookup, universe)
    if op == 'range':
        low, high = (int(s, 0) for s in expr[1:])
        if not 0 <= low <= high <= 65535:
            raise ValueError('扩展权限范围无效')
        return (1 << (high + 1)) - (1 << low)
    if op in ('or', 'xor', 'and'):
        return reduce({'or': or_, 'and': and_, 'xor': xor}[op],
                      (evaluate(item, lookup, universe) for item in expr[1:]))
    return reduce(or_, (evaluate(item, lookup, universe) for item in expr))


def bits(mask):
    while mask:
        bit = mask & -mask
        yield bit.bit_length() - 1
        mask ^= bit


def expand(rows):
    names = sorted({e[1] for _, _, e in rows if e[0] == 'type'})
    attrs = {e[1] for _, _, e in rows if e[0] == 'typeattribute'}
    aliases = {e[1] for _, _, e in rows if e[0] == 'typealias'}
    # 只有具体类型占用位，别名与实际类型共用一位，补集也只在具体类型上求值。
    values = {name: 1 << i for i, name in enumerate(names)}
    universe = (1 << len(names)) - 1
    definitions = defaultdict(list)
    dependencies = {key: set() for key in attrs | aliases}
    for _, _, e in rows:
        if e[0] not in ('typeattributeset', 'typealiasactual'):
            continue
        kind, key, expr = e
        if key not in (attrs if kind == 'typeattributeset' else aliases):
            raise ValueError('未声明的类型或属性 ' + key)
        if kind == 'typealiasactual' and (not isinstance(expr, str) or expr not in values):
            raise ValueError('typealiasactual 目标不是具体类型 ' + str(expr))
        definitions[key].append(expr)

        def reference(ref):
            if ref in dependencies:
                dependencies[key].add(ref)
            elif ref not in values:
                raise ValueError('未声明的类型或属性 ' + ref)
            return 0
        evaluate(expr, reference, universe)
    # 按强连通分量分层。正依赖环求最小不动点，补集或异或跨层时只读已稳定的值。
    order, low, stack, pending = {}, {}, [], set()

    def visit(key):
        low[key] = order[key] = len(order)
        stack.append(key)
        pending.add(key)
        for ref in dependencies[key]:
            if ref not in order:
                visit(ref)
                low[key] = min(low[key], low[ref])
            elif ref in pending:
                low[key] = min(low[key], order[ref])
        if low[key] != order[key]:
            return
        layer = set()
        while key not in layer:
            name = stack.pop()
            pending.remove(name)
            layer.add(name)
            values[name] = 0
        cyclic = len(layer) > 1 or key in dependencies[key]
        if cyclic:
            def check(node, negative=False):
                if isinstance(node, str):
                    if negative and node in layer:
                        raise ValueError('非单调属性循环')
                elif node:
                    for sub in node:
                        check(sub, negative or node[0] in ('not', 'xor'))
            for name in layer:
                if name in aliases:
                    raise ValueError('类型别名循环')
                check(definitions[name])
        while True:
            updated = {name: evaluate(definitions[name], values.__getitem__, universe) for name in layer}
            if not cyclic or all(values[name] == value for name, value in updated.items()):
                values.update(updated)
                break
            values.update(updated)

    for name in dependencies:
        if name not in order:
            visit(name)
    return names, values


def check_policy(addition, *, revised=True):
    rows = baseline(revised) + [('增量', i, expr) for i, expr in enumerate(parse_sexp(addition))]
    names, values = expand(rows)
    classes = {e[1]: set(e[2]) for _, _, e in rows if e[0] == 'class'}
    commons = {e[1]: set(e[2]) for _, _, e in rows if e[0] == 'common'}
    for _, _, e in rows:
        if e[0] == 'classcommon':
            classes[e[1]].update(commons[e[2]])

    def resolve(name):
        if name not in values:
            raise ValueError('未声明的类型或属性 ' + name)
        return values[name]

    def extended(number):
        n = int(number, 0)
        if not 0 <= n <= 65535:
            raise ValueError('扩展权限越界')
        return 1 << n

    def permissions(expr, cls):
        def single(perm):
            if perm not in classes[cls]:
                raise ValueError(f'未声明的权限 {cls} {perm}')
            return {perm}
        return evaluate(expr, single, classes[cls])

    concrete_out = {e[1] for _, _, e in rows if e[0] in ('type', 'typealias')}
    counts = Counter()
    bans = defaultdict(list)
    grants = []
    transitions = {}
    for path, index, e in rows:
        if e[0] == 'typetransition':
            for symbol in (e[1], e[2], e[-1]):
                resolve(symbol)
            if e[3] not in classes:
                raise ValueError('未声明的类 ' + e[3])
            out_symbol = e[-1]
            out_mask = resolve(out_symbol)
            if out_symbol not in concrete_out or out_mask.bit_count() != 1:
                raise ValueError(f'typetransition 输出不是具体类型或合法别名 {out_symbol}')
            out_idx = out_mask.bit_length() - 1
            # 仅对无文件名限定（len == 5）的 typetransition 检查展开后是否产生重复目标冲突
            if len(e) == 5:
                src_mask, dst_mask, cls_name = resolve(e[1]), resolve(e[2]), e[3]
                for s_idx in bits(src_mask):
                    for d_idx in bits(dst_mask):
                        key = (s_idx, d_idx, cls_name)
                        prev = transitions.get(key)
                        if prev is not None and prev != out_idx:
                            raise ValueError(
                                f'重复 typetransition 冲突 {names[s_idx]} {names[d_idx]} {cls_name}: '
                                f'{names[prev]} vs {names[out_idx]}'
                            )
                        transitions[key] = out_idx
        if e[0] not in ('allow', 'neverallow', 'allowx', 'neverallowx'):
            continue
        kind, source, target, cp = e
        counts[kind] += 1
        src = resolve(source)
        dst = None if target == 'self' else resolve(target)
        cls, expr = cp[-2:]
        if cls not in classes:
            raise ValueError('未声明的类 ' + cls)
        operation = cp[0] if kind.endswith('x') else ''
        if operation and operation not in ('ioctl', 'nlmsg'):
            raise ValueError('不支持的扩展权限 ' + operation)
        perms = evaluate(expr, extended, (1 << 65536) - 1) if operation else permissions(expr, cls)
        key = cls, operation
        if kind.startswith('never'):
            bans[key].append((src, dst, perms, (path, index, source, target)))
        else:
            grants.append((key, src, dst, perms))

    # 以规则位置、具体源/目标及权限标识冲突。旧授权与新成员形成的新冲突同样可见。
    @cache
    def applicable(key, src):
        return [(s & src, t, p, label) for s, t, p, label in bans[key] if s & src]

    conflicts = set()
    for key, src, dst, granted in grants:
        cls, op = key
        for common, target, forbidden, label in applicable(key, src):
            if dst is None or target is None:
                targets = None
                if dst is not None:
                    common &= dst
                if target is not None:
                    common &= target
            else:
                targets = dst & target
                if not targets:
                    continue
            overlap = granted & forbidden
            if common and overlap:
                perms = [f'{op} {n:#x}' for n in bits(overlap)] if op else overlap
                for i in bits(common):
                    for j in (bits(targets) if targets is not None else (i,)):
                        for perm in perms:
                            conflicts.add((*label, names[i], names[j], cls, perm))
    applicable.cache_clear()
    return conflicts, counts, names, values


DOMAINS = ('hal_face_default', 'hal_face_camera_worker')


class VendorR61PolicyTests(TestCase):
    def test_patch_pin_and_face_rc(self):
        orig = read_policy('vendor', vendor.POLICY)
        rc = read_policy('vendor', vendor.FACE_RC)
        self.assertEqual(sha256(rc).hexdigest(), vendor.FACE_RC_SOURCE)
        self.assertIn(b'mkdir /data/vendor_de/0/facedata 0770 system system encryption=None', rc)
        patched = vendor.patch(orig)
        self.assertEqual(sha256(patched).hexdigest(), vendor.TARGET)
        self.assertEqual(patched, vendor.restrict(orig, vendor.POLICY) + vendor.ADDITION.encode())
        for path, part in ((vendor.PLAT, 'system'), (vendor.PUBLIC, 'vendor')):
            source = read_policy(part, path)
            self.assertEqual(vendor.patch(source, path), vendor.restrict(source, path))
        with self.assertRaises(ValueError):
            vendor.patch(patched)
    def test_facedata_context_in_system_image(self):
        if not (BASE / 'system.img').is_file():
            self.skipTest('本地 CIL 原件不含 plat_file_contexts，需要宿主机原镜像')
        # 确认 facedata 路径在 plat_file_contexts 中匹配 face_vendor_data_file
        plat_fc = read(BASE / 'system.img', 'system/etc/selinux/plat_file_contexts').decode()
        self.assertIn('/data/vendor_de/[0-9]+/facedata(/.*)? u:object_r:face_vendor_data_file:s0', plat_fc)

    @classmethod
    def setUpClass(cls):
        cls.original = check_policy('', revised=False)[0]

    def test_zero_neverallow_violations_across_four_partitions(self):
        conflicts, counts, names, values = check_policy(vendor.ADDITION)
        self.assertEqual((counts['neverallow'], counts['neverallowx']), (7607, 579))
        self.assertEqual(sorted(conflicts - self.original), [])
        self.assertEqual(self.original - conflicts, set())
        print(f'四分区有 {len(conflicts)} 个历史冲突项，新增 0。仅静态检查，未执行目标平台 CIL 编译。')
        for domain in DOMAINS:
            for attr in ('domain', 'hal_graphics_allocator_client', 'halclientdomain'):
                self.assertTrue(values[domain] & values[attr], (attr, domain))
            for attr in ('base_typeattr_81', 'base_typeattr_75_32_0'):
                self.assertFalse(values[domain] & values[attr], (attr, domain))
        self.assertFalse(values[DOMAINS[1]] & values['halserverdomain'])
        self.assertIn('hal_face_default_tmpfs', names)
        self.assertFalse(values['hal_face_default_tmpfs'] & values['file_type'])

    def test_tmpfs_file_type_collision_guard(self):
        # 若将 hal_face_default_tmpfs 归入 file_type，旧 vendor 的 hal_allocator_default
        # 对 file_type 的 execute/execute_no_trans 规则会立即产生新增冲突。
        delta = check_policy(
            vendor.ADDITION + '(typeattributeset file_type (hal_face_default_tmpfs))\n'
        )[0] - self.original
        self.assertGreater(len(delta), 0)
        self.assertTrue(any('hal_face_default_tmpfs' in c for c in delta))

    def test_duplicate_typetransition_rejected(self):
        # 两个不同具体类型输出同一 (源, 目标, 类) 必报冲突
        dup = vendor.ADDITION + '(typetransition hal_face_default tmpfs_32_0 file tmpfs)\n'
        with self.assertRaisesRegex(ValueError, '重复 typetransition 冲突'):
            check_policy(dup)
        # typeattribute 作 typetransition 输出必拒
        attr_out = vendor.ADDITION + '(typetransition hal_face_default tmpfs_32_0 file tmpfs_32_0)\n'
        with self.assertRaisesRegex(ValueError, '输出不是具体类型'):
            check_policy(attr_out)
        # 指向单成员 typeattribute 的 typealias 必拒，不可绕过具体类型校验
        attr_alias = (
            vendor.ADDITION
            + '(typealias marble_bad_attr_alias)\n'
            + '(typealiasactual marble_bad_attr_alias tmpfs_32_0)\n'
            + '(typetransition hal_face_default tmpfs_32_0 file marble_bad_attr_alias)\n'
        )
        with self.assertRaisesRegex(ValueError, 'typealiasactual 目标不是具体类型'):
            check_policy(attr_alias)
        # 指向同一具体类型的合法 typealias 不应误报重复冲突
        same_alias = (
            vendor.ADDITION
            + '(typealias marble_face_tmpfs_alias)\n'
            + '(typealiasactual marble_face_tmpfs_alias hal_face_default_tmpfs)\n'
            + '(typetransition hal_face_default tmpfs_32_0 file marble_face_tmpfs_alias)\n'
        )
        self.assertEqual(check_policy(same_alias)[0] - self.original, set())

    def test_restrict_only_worker(self):
        rows = baseline(True) + [('增量', i, e) for i, e in enumerate(parse_sexp(vendor.ADDITION))]
        _, v = expand(rows)
        worker = v[DOMAINS[1]]
        self.assertEqual(v['marble_worker'], worker)
        self.assertEqual(v['marble_other_domains'], v['domain'] & ~worker)
        self.assertEqual(v['marble_other_exec_domains'], v['base_typeattr_412'] & ~worker)
        # 单独撤销对新域的排除，原有授权重新在该域生效。
        delta = check_policy(vendor.ADDITION.replace('(typeattributeset marble_worker (hal_face_camera_worker))', ''))[0] - self.original
        self.assertEqual(len(delta), 50)
        self.assertTrue(all(DOMAINS[1] in c[4:6] for c in delta))
        self.assertIn((DOMAINS[1], 'shell_exec', 'file', 'execute_no_trans'), {c[4:] for c in delta})

    def test_face_default_inherits_facedata_access(self):
        rows = baseline(False)
        _, values = expand(rows)
        self.assertTrue(values['hal_face_default'] & values['base_typeattr_640'])
        for cls, needed in (('dir', {'search', 'open', 'write', 'add_name'}),
                            ('file', {'open', 'read', 'write', 'create'})):
            self.assertTrue(any(rule[:3] == ['allow', 'base_typeattr_640', 'face_vendor_data_file']
                                and rule[3][0] == cls and needed <= set(rule[3][1])
                                for _, _, rule in rows))

    def test_frame_and_libraries(self):
        rules = parse_sexp(vendor.ADDITION)
        allows = [e for e in rules if e[0] == 'allow']
        for src, dst in (DOMAINS, DOMAINS[::-1]):
            self.assertIn(['allow', src, dst, ['memfd_file', ['read', 'write', 'getattr', 'map']]], allows)
            self.assertIn(['allow', src, dst, ['fd', ['use']]], allows)
            for target in ('vendor_file_32_0', 'same_process_hal_file_32_0'):
                self.assertTrue(any(e[1:3] == [src, target] and e[3][0] == 'file'
                                    and 'execute' in e[3][1] for e in allows))
        # Linux 5.10 GKI memfd/tmpfs 与相机/图形服务双向帧缓冲最小权限核验
        self.assertIn(['allow', 'hal_face_default_tmpfs', 'tmpfs_32_0', ['filesystem', ['associate']]], allows)
        self.assertIn(['allow', 'cameraserver_32_0', 'hal_face_camera_worker', ['fd', ['use']]], allows)
        self.assertIn(['allow', 'hal_face_camera_worker', 'cameraserver_tmpfs_32_0', ['file', ['read', 'write', 'getattr', 'map']]], allows)
        for dom in DOMAINS:
            self.assertIn(['allow', dom, 'hal_face_default_tmpfs',
                           ['file', ['create', 'read', 'write', 'getattr', 'setattr', 'map', 'append', 'lock', 'unlink', 'open']]], allows)
        self.assertEqual(len(allows), 92)
        self.assertEqual([e for e in rules if e[0] == 'typetransition'], [
            ['typetransition', 'hal_face_default', 'hal_face_default_exec', 'process', 'hal_face_camera_worker'],
            ['typetransition', 'hal_face_default', 'tmpfs_32_0', 'file', 'hal_face_default_tmpfs'],
            ['typetransition', 'hal_face_camera_worker', 'tmpfs_32_0', 'file', 'hal_face_default_tmpfs'],
        ])

    def test_fork(self):
        line = '(typeattributeset halclientdomain (hal_face_default hal_face_camera_worker))'
        self.assertIn(line, vendor.ADDITION)
        delta = check_policy(vendor.ADDITION.replace(line, ''))[0] - self.original
        self.assertEqual(len(delta), 4)
        self.assertEqual({(Path(p).name, a, b, *detail) for p, _, a, b, *detail in delta},
                         {(file, attr, 'domain', d, d, 'process', 'fork') for d in DOMAINS for file, attr in
                          [('plat_sepolicy.cil', 'base_typeattr_81'), ('plat_pub_versioned.cil', 'base_typeattr_75_32_0')]})

    def assertConflict(self, rule, expected, sources):
        delta = check_policy(rule, revised=False)[0] - self.original
        self.assertEqual({(c[2], *c[4:]) for c in delta}, {(s, *expected) for s in sources})
        self.assertEqual(len(delta), len(sources))

    def test_execute_no_trans(self):
        self.assertConflict('(allow hal_face_default hal_face_default_exec (file (execute_no_trans)))',
                            (DOMAINS[0], 'hal_face_default_exec', 'file', 'execute_no_trans'),
                            ['base_typeattr_402_32_0', 'base_typeattr_700'])

    def test_allocator_find(self):
        self.assertConflict('(allow hal_face_default hal_graphics_allocator_hwservice_32_0 (hwservice_manager (find)))',
                            (DOMAINS[0], 'hal_graphics_allocator_hwservice', 'hwservice_manager', 'find'),
                            ['base_typeattr_370_32_0', 'base_typeattr_654'])

    def test_ioctl(self):
        self.assertConflict('(allowx untrusted_app self (ioctl tcp_socket (0x6900)))',
                            ('untrusted_app', 'untrusted_app', 'tcp_socket', 'ioctl 0x6900'),
                            ['untrusted_app_all', 'untrusted_app'])

    def test_alias_and_nested_complement(self):
        text = '''(type a)(type b)(type c)(typealias x)(typealiasactual x a)
          (typeattribute outer)(typeattribute inner)
          (typeattributeset outer (and (not (inner)) (xor (or (x) (b)) (a))))
          (typeattributeset inner (a c))'''
        _, v = expand([('', i, e) for i, e in enumerate(parse_sexp(text))])
        self.assertEqual(v['outer'], v['b'])
        self.assertEqual(v['x'], v['a'])


class SyntaxTests(TestCase):
    def test_strict_syntax(self):
        for text, error in [('(type a', '括号未闭合'), ('(type a))', '多余右括号'), ('(type "a)', '字符串未闭合')]:
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, '^' + error + '$'):
                parse_sexp(text)
        self.assertEqual(parse_sexp('(x "a;(b)") ; 注释'), [['x', '"a;(b)"']])

    def test_undeclared(self):
        for bad in ['(typeattributeset bad (domain))', '(typeattributeset domain (bad))',
                    '(allow bad self (process (fork)))']:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, '^未声明的类型或属性 bad$'):
                check_policy(bad)

    def test_stratified_fixed_point(self):
        expr = '(type a)(type b)(typeattribute first)(typeattribute second)(typeattribute outside)'
        expr += '(typeattributeset outside (not (first)))(typeattributeset first (second))'
        expr += '(typeattributeset second (first b))'
        _, v = expand([('', i, e) for i, e in enumerate(parse_sexp(expr))])
        self.assertEqual((v['first'], v['second'], v['outside']), (v['b'], v['b'], v['a']))
        with self.assertRaisesRegex(ValueError, '非单调属性循环'):
            expand([('', i, e) for i, e in enumerate(parse_sexp(expr.replace('(first b)', '(not (first))')))])
