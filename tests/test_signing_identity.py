"""Source handoffs must never silently replace the user's stable Mac identity."""
import importlib.util
from pathlib import Path
import subprocess
import sys

import pytest


def load_script(name):
    path = Path(__file__).resolve().parents[1] / 'scripts' / (name + '.py')
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize('existing', ['none', 'password_only', 'identity_only', 'empty_password', 'empty_identity'])
def test_incomplete_identity_never_creates_or_replaces_signing_files(tmp_path, monkeypatch, existing):
    signing = load_script('sign_app')
    identity_dir = tmp_path / 'signing'
    monkeypatch.setattr(signing, 'IDENTITY', identity_dir)
    if existing != 'none':
        identity_dir.mkdir()
    if existing in ('identity_only', 'empty_password', 'empty_identity'):
        (identity_dir / 'identity.p12').write_bytes(b'' if existing == 'empty_identity' else b'original-identity')
    if existing in ('password_only', 'empty_password', 'empty_identity'):
        (identity_dir / 'password').write_text('' if existing == 'empty_password' else 'original-password')
    before = {p.name: p.read_bytes() for p in identity_dir.glob('*')}
    commands = []
    monkeypatch.setattr(signing, 'run', lambda *args, **kwargs: commands.append(args))
    with pytest.raises(RuntimeError, match='固定签名材料'):
        signing.sign(tmp_path / 'Toolbox.app')
    assert commands == []
    assert {p.name: p.read_bytes() for p in identity_dir.glob('*')} == before
    if existing == 'none':
        assert not identity_dir.exists()


def test_existing_identity_is_read_without_rewriting_it(tmp_path, monkeypatch):
    signing = load_script('sign_app')
    monkeypatch.setattr(signing, 'IDENTITY', tmp_path)
    identity, password = tmp_path / 'identity.p12', tmp_path / 'password'
    identity.write_bytes(b'original-identity')
    password.write_text('original-password\n')
    monkeypatch.setattr(signing, 'certificate_fingerprint', lambda *args: signing.EXPECTED_CERTIFICATE_SHA1)
    assert signing.require_signing_identity() == (identity, password, signing.EXPECTED_CERTIFICATE_SHA1)
    assert identity.read_bytes() == b'original-identity'
    assert password.read_text() == 'original-password\n'


def test_other_certificate_is_rejected_before_keychain_or_signing(tmp_path, monkeypatch):
    signing = load_script('sign_app')
    monkeypatch.setattr(signing, 'IDENTITY', tmp_path)
    identity, password = tmp_path / 'identity.p12', tmp_path / 'password'
    identity.write_bytes(b'another-existing-identity')
    password.write_text('another-password')
    commands = []
    monkeypatch.setattr(signing, 'certificate_fingerprint', lambda *args: 'AA' * 20)
    monkeypatch.setattr(signing, 'run', lambda *args, **kwargs: commands.append(args))
    with pytest.raises(RuntimeError, match='身份不匹配'):
        signing.sign(tmp_path / 'Toolbox.app')
    assert commands == []
    assert identity.read_bytes() == b'another-existing-identity'
    assert password.read_text() == 'another-password'


def test_build_refuses_missing_identity_before_touching_stage(tmp_path, monkeypatch):
    signing = load_script('sign_app')
    monkeypatch.setitem(sys.modules, 'sign_app', signing)
    monkeypatch.setattr(signing, 'IDENTITY', tmp_path / 'missing-signing')
    build = load_script('build_app')
    stage = tmp_path / 'stage.app'
    stage.mkdir()
    original = stage / 'existing-file'
    original.write_text('keep')
    monkeypatch.setattr(build, 'STAGE', stage)
    with pytest.raises(RuntimeError, match='固定签名材料'):
        build.main()
    assert original.read_text() == 'keep'


def test_signing_command_failure_never_exposes_password_arguments(monkeypatch):
    signing = load_script('sign_app')
    def fail(command, **kwargs):
        raise subprocess.CalledProcessError(1, command, stderr=b'identity import failed')
    monkeypatch.setattr(signing.subprocess, 'check_output', fail)
    with pytest.raises(RuntimeError, match='identity import failed') as error:
        signing.run('security', 'import', 'identity.p12', '-P', 'private-test-password')
    assert 'private-test-password' not in str(error.value)
    assert error.value.__suppress_context__
