"""Compile and sign an r17 product APK with the Android SDK and a JDK."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from build_about_overlay import build_overlay, extract_settings_apk
from prepare_dsu_r10_product import APK as PREVIOUS_REFRESH_APK
from prepare_dsu_r13_product import ASSETS as R13_ASSETS, PAIR_PATH
from prepare_dsu_r14_product import ASSETS as R14_ASSETS
from prepare_dsu_r17_product import (
    ABOUT_PATH, ASSETS, CARRIER_PATH, EXECUTABLE_SOURCES, REFRESH_PATH, RELEASE,
    about_build_record, executable_build_record,
)
from prepare_dsu_r17_system import SOURCE as BASELINE_SYSTEM_TAR
from prepare_dsu_r7_product import ROOT
from stage_r26_pairing import (
    JAVA_FILES as R26_PAIR_JAVA, PAIR_APK as R26_PAIR_APK, PAIR_CERT_SHA256,
    SOURCE_DIR as R26_PAIR_SOURCE, pairing_build_record,
)
from stage_r29_refresh_startup import (
    JAVA_FILES as R29_REFRESH_JAVA, REFRESH_APK as R29_REFRESH_APK,
    SOURCE_DIR as R29_REFRESH_SOURCE, refresh_build_record,
)
from stage_r32_refresh_replay import (
    JAVA_FILES as R32_REFRESH_JAVA, REFRESH_APK as R32_REFRESH_APK,
    SOURCE_DIR as R32_REFRESH_SOURCE, refresh_build_record as r32_refresh_build_record,
)


COMPONENTS = {
    'refresh-rate': (REFRESH_PATH, PREVIOUS_REFRESH_APK, '33'),
    'carrier-defaults': (CARRIER_PATH, R14_ASSETS[CARRIER_PATH], '34'),
    'bluetooth-pair': (PAIR_PATH, R13_ASSETS[PAIR_PATH], '33'),
    'bluetooth-pair-r26': (PAIR_PATH, ASSETS[PAIR_PATH], '33'),
    'refresh-rate-r29': (REFRESH_PATH, ASSETS[REFRESH_PATH], '33'),
    'refresh-rate-r32': (REFRESH_PATH, R29_REFRESH_APK, '33'),
}
PASSWORD_ENV = 'MARBLE_APK_STORE_PASSWORD'


def run(*command):
    subprocess.run([str(arg) for arg in command], check=True)


def sign_apk(unsigned, signed, zipalign, apksigner, keystore, alias):
    aligned = unsigned.with_name('aligned.apk')
    run(zipalign, '-f', '4', unsigned, aligned)
    run('java', '-jar', apksigner, 'sign', '--ks', keystore, '--ks-key-alias', alias,
        '--ks-pass', f'env:{PASSWORD_ENV}', '--v4-signing-enabled', 'false', '--out', signed, aligned)
    run('java', '-jar', apksigner, 'verify', '--print-certs', signed)
    run(zipalign, '-c', '4', signed)


def verify_project_certificate(apksigner, apk):
    certificates = subprocess.check_output([
        'java', '-Dfile.encoding=UTF-8', '-jar', str(apksigner), 'verify', '--print-certs', str(apk),
    ], text=True, encoding='utf-8')
    fingerprints = [line.partition(': ')[2] for line in certificates.splitlines()
                    if line.startswith('Signer #') and ' certificate SHA-256 digest: ' in line]
    if fingerprints != [PAIR_CERT_SHA256]:
        raise ValueError(f'{apk.name} must retain the project signing certificate')


def build(sdk, keystore, alias, component='refresh-rate', *, settings=None, about_version=RELEASE):
    if component == 'about':
        build_about(sdk, keystore, alias, settings, about_version)
        return
    apk_path, previous_apk, min_api = COMPONENTS[component]
    if component == 'bluetooth-pair-r26':
        sources, java_files, output = R26_PAIR_SOURCE, R26_PAIR_JAVA, R26_PAIR_APK
        record_for = pairing_build_record
    elif component == 'refresh-rate-r29':
        sources, java_files, output = R29_REFRESH_SOURCE, R29_REFRESH_JAVA, R29_REFRESH_APK
        record_for = refresh_build_record
    elif component == 'refresh-rate-r32':
        sources, java_files, output = R32_REFRESH_SOURCE, R32_REFRESH_JAVA, R32_REFRESH_APK
        record_for = r32_refresh_build_record
    else:
        source_directory, java_files = EXECUTABLE_SOURCES[apk_path]
        sources, output = ROOT / source_directory, ASSETS[apk_path]

        def record_for(content):
            return executable_build_record(apk_path, content)
    sdk = sdk.resolve()
    keystore = keystore.resolve(strict=True)
    android_jar = sdk / 'platforms/android-36/android.jar'
    tools = sdk / 'build-tools/36.0.0'
    suffix = '.exe' if os.name == 'nt' else ''
    aapt2 = tools / f'aapt2{suffix}'
    zipalign = tools / f'zipalign{suffix}'
    d8 = tools / 'lib/d8.jar'
    apksigner = tools / 'lib/apksigner.jar'
    stubs = tools / 'core-lambda-stubs.jar'
    for path in (android_jar, aapt2, zipalign, d8, apksigner, stubs, previous_apk):
        if not path.is_file():
            raise FileNotFoundError(path)
    input_hashes = record_for(b'')['sources_sha256']
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as scratch:
        staging = Path(scratch)
        classes = staging / 'classes'
        classes.mkdir()
        bootclasspath = os.pathsep.join(map(str, (android_jar, stubs)))
        run('javac', '-encoding', 'UTF-8', '-source', '8', '-target', '8',
            '-bootclasspath', bootclasspath, '-d', classes,
            *(sources / name for name in java_files))
        bytecode = staging / 'classes.jar'
        with ZipFile(bytecode, 'w', ZIP_DEFLATED) as jar:
            for path in sorted(classes.rglob('*.class')):
                jar.write(path, path.relative_to(classes).as_posix())
        run('java', '-cp', d8, 'com.android.tools.r8.D8', '--release', '--min-api', min_api,
            '--lib', android_jar, '--output', staging, bytecode)
        unsigned = staging / 'unsigned.apk'
        run(aapt2, 'link', '-I', android_jar, '--manifest', sources / 'AndroidManifest.xml', '-o', unsigned)
        with ZipFile(unsigned, 'a', ZIP_DEFLATED) as apk:
            apk.write(staging / 'classes.dex', 'classes.dex')
        signed = staging / output.name
        sign_apk(unsigned, signed, zipalign, apksigner, keystore, alias)
        with ZipFile(previous_apk) as previous, ZipFile(signed) as updated:
            if previous.read('classes.dex') == updated.read('classes.dex'):
                raise ValueError(f'Compiled {component} APK still contains the original DEX')
        if component in ('bluetooth-pair-r26', 'refresh-rate-r29', 'refresh-rate-r32'):
            verify_project_certificate(apksigner, signed)
        record = record_for(signed.read_bytes())
        if input_hashes != record['sources_sha256']:
            raise ValueError(f'{component} sources changed during compilation')
        build_record = staging / 'sources.json'
        build_record.write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
        signed.replace(output)
        build_record.replace(output.with_suffix('.sources.json'))
    print(output)


def build_about(sdk, keystore, alias, settings, version=RELEASE):
    sdk = sdk.resolve()
    keystore = keystore.resolve(strict=True)
    if settings is not None:
        settings = settings.resolve(strict=True)
    android_jar = sdk / 'platforms/android-36/android.jar'
    tools = sdk / 'build-tools/36.0.0'
    suffix = '.exe' if os.name == 'nt' else ''
    aapt2 = tools / f'aapt2{suffix}'
    zipalign = tools / f'zipalign{suffix}'
    apksigner = tools / 'lib/apksigner.jar'
    settings_input = settings if settings is not None else BASELINE_SYSTEM_TAR
    for path in (android_jar, aapt2, zipalign, apksigner, settings_input):
        if not path.is_file():
            raise FileNotFoundError(path)
    output = ROOT / 'work/dsu' / version / 'about/MarblePortAbout.apk'
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as scratch:
        staging = Path(scratch)
        if settings is None:
            settings = extract_settings_apk(BASELINE_SYSTEM_TAR, staging / 'Settings.apk')
        unsigned = build_overlay(aapt2, android_jar, settings, staging, version)
        signed = staging / output.name
        sign_apk(unsigned, signed, zipalign, apksigner, keystore, alias)
        if version == 'r32':
            verify_project_certificate(apksigner, signed)
        build_record = staging / 'about-build.json'
        record = about_build_record(signed.read_bytes())
        record['release'] = version
        build_record.write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
        signed.replace(output)
        build_record.replace(output.with_suffix('.build.json'))
    print(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--component', choices=(*COMPONENTS, 'about'), default='refresh-rate')
    parser.add_argument('--settings', type=Path,
                        help='Override the Settings APK read from the r15 system tar by --component about')
    parser.add_argument('--about-version', choices=(RELEASE, 'r18', 'r19', 'r20', 'r21', 'r22', 'r23', 'r24', 'r25', 'r26', 'r27', 'r28', 'r29', 'r32'),
                        help='Choose the release displayed by the About overlay')
    parser.add_argument('--sdk', type=Path, required=True)
    parser.add_argument('--keystore', type=Path, required=True)
    parser.add_argument('--alias', required=True)
    args = parser.parse_args()
    if (args.settings is not None or args.about_version is not None) and args.component != 'about':
        parser.error('--settings and --about-version are only used by --component about')
    if not os.environ.get(PASSWORD_ENV):
        parser.error(f'Set {PASSWORD_ENV} for the selected APK signing key')
    build(args.sdk, args.keystore, args.alias, args.component, settings=args.settings,
          about_version=args.about_version or RELEASE)


if __name__ == '__main__':
    main()
