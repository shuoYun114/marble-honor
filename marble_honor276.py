"""MagicOS scheduling trial on the Lunaris 5.10.276 host."""
from hashlib import sha256
from marble_perf276 import TARGET, LATE

RC = 'etc/init/init.oddo.rc'
CAPE = 'bin/init.kernel.post_boot-cape.sh'
SOURCE = {RC:'45651b48ac6851debe91aeb5e71563897fecdcaa06192190860edc4382a788a9',
          CAPE:TARGET[CAPE], LATE:TARGET[LATE]}


def patch(path, data):
    if sha256(data).hexdigest() != SOURCE[path]:
        raise ValueError(path)
    if path == RC:
        return data + b'''
on post-fs
    mkdir /dev/cpuset/game 0755 system system
    write /dev/cpuset/game/mems 0
    write /dev/cpuset/game/cpus 0-7
    write /dev/cpuctl/boost/cpu.shares 1536
    write /dev/cpuctl/vip/cpu.shares 1536
    write /dev/cpuctl/graphics/cpu.shares 1280
'''
    if path == LATE:
        return data.replace(b'getprop ro.product.name', b'getprop ro.product.vendor.device')
    # Match the active Lunaris touch policy. Preserve the separate power-key boost.
    return (data.replace(b'echo 1228800 0 0 0 0 0 0 0 > /proc/sys/walt/input_boost/input_boost_freq',
                         b'echo 1132800 0 0 0 0 0 0 0 > /proc/sys/walt/input_boost/input_boost_freq')
                .replace(b'echo 120 > /proc/sys/walt/input_boost/input_boost_ms',
                         b'echo 100 > /proc/sys/walt/input_boost/input_boost_ms')
                .replace(b'echo 4-7 > /dev/cpuset/foreground/boost/cpus\n',b'')
                .replace(b'echo 0-7 > /dev/cpuset/audio-app/cpus\n',b''))

PINS = {'etc/init/init.oddo.rc': 'ef144ef5ba93dae339ae53279a68ad6bf352f95f0a4944301e12f4d01b3e048b', 'bin/init.kernel.post_boot-cape.sh': 'e685c13b2a829adaebbc8a013ff6cbad7c5cde7e6654d12e0b862bff31dbc0b0', 'bin/init.kernel.post_boot.sh': 'daefd1a36ed326d01df12293fa98b242c4b4f1abbaf46e4cae5d5360288f952d'}
