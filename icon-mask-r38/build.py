"""Build and sign the standalone r38 icon mask overlay."""

import argparse
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


PROJECT = Path(__file__).resolve().parent
PASSWORD_ENV = 'MARBLE_APK_STORE_PASSWORD'
KEY_PASSWORD_ENV = 'MARBLE_APK_KEY_PASSWORD'


def run(*command):
    subprocess.run([str(arg) for arg in command], check=True)


def build(sdk, keystore, alias, output):
    tools = sdk / 'build-tools/36.0.0'
    android_jar = sdk / 'platforms/android-36/android.jar'
    suffix = '.exe' if os.name == 'nt' else ''
    aapt2 = tools / f'aapt2{suffix}'
    zipalign = tools / f'zipalign{suffix}'
    apksigner = tools / 'lib/apksigner.jar'
    for path in (aapt2, zipalign, apksigner, android_jar, keystore):
        if not path.is_file():
            raise FileNotFoundError(f'Required file missing: {path}')

    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as scratch:
        staging = Path(scratch)
        compiled = staging / 'resources.zip'
        unsigned = staging / 'unsigned.apk'
        aligned = staging / 'aligned.apk'
        signed = staging / 'signed.apk'
        run(aapt2, 'compile', '--dir', PROJECT / 'res', '-o', compiled)
        run(aapt2, 'link', '-I', android_jar, '--manifest', PROJECT / 'AndroidManifest.xml',
            '--no-resource-deduping', '--no-resource-removal', '-o', unsigned, compiled)
        run(zipalign, '-f', '4', unsigned, aligned)
        key_password = []
        if os.environ.get(KEY_PASSWORD_ENV):
            key_password = ['--key-pass', f'env:{KEY_PASSWORD_ENV}']
        run('java', '-jar', apksigner, 'sign', '--ks', keystore, '--ks-key-alias', alias,
            '--ks-pass', f'env:{PASSWORD_ENV}', *key_password, '--v4-signing-enabled', 'false',
            '--out', signed, aligned)
        run('java', '-jar', apksigner, 'verify', '--print-certs', signed)
        run(zipalign, '-c', '4', signed)
        signed.replace(output)
    print(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk', type=Path, required=True, help='Android SDK root')
    parser.add_argument('--keystore', type=Path, default=os.environ.get('MARBLE_KEYSTORE'),
                        help='Signing keystore (defaults to MARBLE_KEYSTORE)')
    parser.add_argument('--alias', default=os.environ.get('MARBLE_KEY_ALIAS'),
                        help='Signing key alias (defaults to MARBLE_KEY_ALIAS)')
    parser.add_argument('--output', type=Path, default=PROJECT / 'out/MarblePortIconMask.apk',
                        help='Destination APK (defaults to out/MarblePortIconMask.apk in this project)')
    args = parser.parse_args()
    if args.keystore is None or not args.alias or not os.environ.get(PASSWORD_ENV):
        parser.error(f'Set MARBLE_KEYSTORE, MARBLE_KEY_ALIAS and {PASSWORD_ENV}. '
                     'The --keystore and --alias options override the first two variables.')
    try:
        build(args.sdk, args.keystore, args.alias, args.output)
    except (OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
