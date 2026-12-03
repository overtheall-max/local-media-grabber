"""Stable local signing identity; no global trust or privacy database changes."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
IDENTITY = ROOT / 'runtime/signing'
# Existing identity recorded by the original Mac project; not a new certificate.
EXPECTED_CERTIFICATE_SHA1 = '740A8821DB333935ED9D9063AB13A58FE65617A9'


def run(*args, **kwargs):
    try:
        return subprocess.check_output([str(x) for x in args], stderr=subprocess.PIPE, **kwargs)
    except subprocess.CalledProcessError as exc:
        # Also protect callers importing sign(), such as build_app.py: the raw
        # CalledProcessError would include security's password-bearing arguments.
        detail = exc.stderr.decode(errors='replace') if isinstance(exc.stderr, bytes) else exc.stderr
        raise RuntimeError(f'{Path(str(args[0])).name} 签名命令失败：{detail or "未提供错误详情"}') from None


def certificate_fingerprint(identity, password_file):
    with tempfile.TemporaryDirectory(prefix='media-sign-check-') as temporary:
        public = Path(temporary) / 'public.pem'
        run('openssl', 'pkcs12', '-in', identity, '-passin', 'file:' + str(password_file),
            '-clcerts', '-nokeys', '-out', public)
        value = run('openssl', 'x509', '-in', public, '-noout', '-fingerprint', '-sha1', text=True)
        return value.strip().split('=')[-1].replace(':', '').upper()


def require_signing_identity():
    """A rebuild must reuse the existing identity, including after a source-only handoff."""
    identity, password_file = IDENTITY/'identity.p12', IDENTITY/'password'
    try:
        valid = (identity.is_file() and identity.stat().st_size > 0
                 and password_file.is_file() and bool(password_file.read_text().strip()))
    except (OSError, UnicodeError):
        valid = False
    if not valid:
        raise RuntimeError(
            '固定签名材料缺失、为空或不可读取。请在原机器恢复 runtime/signing/identity.p12 '
            '及配套 password 后重建；精简源码包不包含它们。不会自动创建或更换签名身份。'
        )
    fingerprint = certificate_fingerprint(identity, password_file)
    if fingerprint != EXPECTED_CERTIFICATE_SHA1:
        raise RuntimeError('签名证书与项目固定身份不匹配，已停止构建。请恢复原机器的配套签名材料；不会使用另一身份替换现用 App。')
    return identity, password_file, fingerprint


def sign(app):
    identity, password_file, fingerprint = require_signing_identity()
    with tempfile.TemporaryDirectory(prefix='media-sign-') as temporary:
        tmp = Path(temporary)
        password = password_file.read_text().strip()
        # Apple's PKCS12 importer requires the older transport algorithms.
        run('openssl','pkcs12','-in',identity,'-passin','file:'+str(password_file),
            '-nodes','-out',tmp/'import.pem')
        (tmp/'import.pem').chmod(0o600)
        run('openssl','pkcs12','-export','-in',tmp/'import.pem','-out',tmp/'import.p12',
            '-keypbe','PBE-SHA1-3DES','-certpbe','PBE-SHA1-3DES','-macalg','sha1',
            '-passout','file:'+str(password_file))
        keychain = tmp/'build.keychain-db'
        # A disposable, explicitly selected keychain avoids touching login keys.
        search_list = run('security','list-keychains','-d','user',text=True)
        original = [line.strip().strip('"') for line in search_list.splitlines() if line.strip()]
        try:
            run('security','create-keychain','-p',password,keychain)
            run('security','unlock-keychain','-p',password,keychain)
            run('security','import',tmp/'import.p12','-k',keychain,'-P',password,'-T','/usr/bin/codesign')
            # Pin both certificate and bundle id, never an identifier-only requirement.
            requirement=f'=designated => identifier "local.media.grabber" and certificate leaf = H"{fingerprint}"'
            run('codesign','--force','--sign',fingerprint,'--keychain',keychain,
                '--timestamp=none','--requirements',requirement,app)
            run('codesign','--verify','--deep','--strict',app)
        finally:
            if keychain.exists():
                subprocess.run(['security','delete-keychain',str(keychain)],capture_output=True)
            run('security','list-keychains','-d','user','-s',*original)


if __name__ == '__main__':
    import sys
    try:
        sign(Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/'夜之主的工具箱.app')
        print('Stable certificate-pinned local signature verified.')
    except subprocess.CalledProcessError as exc:
        # Never print command arguments: security arguments contain a local password.
        raise SystemExit(exc.stderr.decode(errors='replace') if isinstance(exc.stderr,bytes) else exc.stderr)
    except RuntimeError as exc:
        raise SystemExit(str(exc))
