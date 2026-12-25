"""Compare service DEX references and Binder implementations with the actual DSU."""
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
from tempfile import TemporaryDirectory
import subprocess
from marble_image import Image
from marble_se276 import SERVICE


def dex(path, app=False):
    program = r'''
    /Class descriptor/ { owner=$4; print "C",owner; scan=owner ~ /^'L(com\/android\/se\/|com\/tms\/|android\/hardware\/secure_element\/)/ }
    /Superclass +:/ || /^    #[0-9]+ +: 'L/ {print "P",owner,$3}
    $1=="name" {name=$3}
    $1=="type" {type=$3}
    $1=="access" && name!="" {print ($0 ~ /ABSTRACT/ ? "A":"M"),owner,name,type; name=""}
    scan && /invoke-.*}, L(android\/|com\/android\/internal\/)/ {sub(/^.*}, /,""); sub(/ .*/,""); sub(/\./," "); sub(/:/," "); print "R",$0}
    scan && /[is](get|put).*[, ]L(android\/|com\/android\/internal\/).*;\./ {sub(/^.*, L/,"L"); sub(/ .*/,""); sub(/\./," "); sub(/:/," "); print "R",$0}
    '''
    with subprocess.Popen(['dexdump', *(['-d'] if app else []), path], stdout=subprocess.PIPE) as p:
        rows = subprocess.check_output(['awk', program], stdin=p.stdout, text=True)
        if p.wait():
            raise ValueError(path)
    classes, refs = {}, set()
    for line in rows.replace("'", '').splitlines():
        kind, owner, *args = line.split()
        if kind == 'C':
            classes[owner] = ([], {})
        elif kind == 'P':
            classes[owner][0].append(args[0])
        elif kind == 'R':
            refs.add((owner, *args))
        else:
            classes[owner][1][tuple(args)] = kind
    return classes, refs


def check(system_image='linux-dsu/r66-marble'):
    system = Image(system_image)
    boot = system.dump('system/etc/classpaths/bootclasspath.pb')
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / 'service.apk'
        path.write_bytes(system.dump(SERVICE))
        classes, refs = dex(path, True)
        for module, jar in [('art', 'core-oj.jar'), ('os.statsd', 'framework-statsd.jar')]:
            payload = Path(tmp) / 'apex.img'
            with ZipFile(BytesIO(system.dump(f'system/apex/com.android.{module}.apex'))) as apex:
                payload.write_bytes(apex.read('apex_payload.img'))
            path = Path(tmp) / jar
            path.write_bytes(Image(payload).dump('javalib/' + jar))
            classes.update(dex(path)[0])
        for jar in ('framework', 'framework-nfc', 'com.hihonor.nfc', 'telephony-common'):
            name = 'system/framework/' + jar + '.jar'
            if ('/' + name).encode() not in boot:
                raise ValueError(name)
            path = Path(tmp) / (jar + '.jar')
            path.write_bytes(system.dump(name))
            classes.update(dex(path)[0])

    def resolves(owner, key, concrete=False):
        if owner not in classes:
            return False
        parents, members = classes[owner]
        if key in members:
            return not concrete or members[key] == 'M'
        return key[0] != '<init>' and any(resolves(p, key, concrete) for p in parents)

    missing = [r for r in sorted(refs) if not resolves(r[0], r[1:])]
    if not refs:
        raise ValueError('No DEX references')
    print(len(refs), 'unique Android references from service and HAL code, unresolved:', len(missing))
    for suffix in ('Service', 'Reader', 'Session', 'Channel'):
        iface = 'Landroid/se/omapi/ISecureElement' + suffix
        impl, = [c for c, (parents, _) in classes.items() if c.startswith('Lcom/android/se/') and iface + '$Stub;' in parents]
        required = [key for key, kind in classes[iface + ';'][1].items() if kind == 'A']
        if not required:
            raise ValueError(iface)
        print(impl, len(required), 'required methods')
        missing.extend((impl, *key) for key in required if not resolves(impl, key, True))
    if missing:
        raise ValueError('Unresolved SE API: ' + repr(missing[:10]))


if __name__ == '__main__':
    import sys
    check(sys.argv[1] if len(sys.argv) > 1 else 'linux-dsu/r66-marble')
