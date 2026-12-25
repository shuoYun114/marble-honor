"""为 r60 独立静态尺寸 RRO 生成一次性签名，保留签好的固定资源。"""
from pathlib import Path
import os
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import marble_capsule as capsule


def main():
    with TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        capsule.compile_candidate(scratch)
        manifest = scratch / 'AndroidManifest.xml'
        manifest.write_text((HERE / manifest.name).read_text().replace('local.marble.port.systemui.position"',
                                                                      'local.marble.port.systemui.position.r60"'))
        raw = scratch / 'r60.apk'
        aligned = scratch / 'aligned.apk'
        signed = scratch / 'MarblePanelPositionR60.apk'
        store = scratch / 'trial.p12'
        capsule.tool('aapt2', 'link', '-I', scratch / 'framework-res.apk', '--manifest', manifest,
                     '--no-resource-deduping', '--no-resource-removal', '-o', raw, scratch / 'compiled.zip')
        subprocess.run(['zipalign', '4', raw, aligned], check=True)
        env = dict(os.environ, RRO_TRIAL=secrets.token_urlsafe(34))
        subprocess.run(['keytool', '-genkeypair', '-keyalg', 'RSA', '-keysize', '3072', '-validity', '10000',
                        '-dname', 'CN=Marble r60 position trial', '-alias', 'r60-position', '-keystore', store,
                        '-storepass:env', 'RRO_TRIAL', '-noprompt'], env=env, check=True)
        subprocess.run(['apksigner', 'sign', '--ks', store, '--ks-pass', 'env:RRO_TRIAL',
                        '--v1-signing-enabled', 'false', '--v4-signing-enabled', 'false', '--out', signed, aligned],
                       stdin=subprocess.DEVNULL, env=env, check=True)
        subprocess.run(['apksigner', 'verify', '--print-certs', signed], check=True)
        with (HERE / signed.name).open('xb') as output:
            output.write(signed.read_bytes())


if __name__ == '__main__':
    main()
