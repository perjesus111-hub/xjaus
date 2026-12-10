#!/usr/bin/env python3
"""Construct one native payload, then package it as DEB/RPM without npm/FPM.

Unsigned packaging only; no installation, signing, upload or runtime acceptance.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import zipfile


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_tree(expected, actual):
    def snapshot(root):
        if any(f.is_symlink() for f in root.rglob('*')):
            raise ValueError('readback mismatch: symlink')
        return {str(f.relative_to(root)): (digest(f), f.stat().st_mode & 0o777)
                for f in root.rglob('*') if f.is_file() and 'DEBIAN' not in f.relative_to(root).parts}
    if snapshot(expected) != snapshot(actual):
        raise ValueError('readback mismatch')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--build', required=True, type=Path)
    p.add_argument('--electron-zip', required=True, type=Path)
    p.add_argument('--electron-sha256', required=True)
    p.add_argument('--output', required=True, type=Path)
    p.add_argument('--dpkg-deb', default='dpkg-deb')
    p.add_argument('--rpmbuild', default='rpmbuild')
    p.add_argument('--stage-only', action='store_true', help='Payload smoke only, not native package acceptance')
    a = p.parse_args()
    build = a.build.resolve()
    provenance = json.loads((build/'provenance.json').read_text())
    if provenance['status'] != 'built-and-tests-passed':
        raise ValueError('a tested build receipt is required')
    for name in ('app.asar', 'xjaus_backend'):
        if digest(build/name) != provenance['artifacts'][name]:
            raise ValueError('payload digest mismatch: '+name)
    if digest(a.electron_zip) != a.electron_sha256:
        raise ValueError('Electron digest mismatch')
    out = a.output.resolve()
    out.mkdir(mode=0o700)
    root = out/'payload'
    app = root/'opt/XJAUS'
    app.mkdir(parents=True)
    with zipfile.ZipFile(a.electron_zip) as z:
        seen = set()
        for item in z.infolist():
            rel = Path(item.filename)
            if rel.is_absolute() or any(x in ('.', '..') for x in rel.parts) or '\\' in item.filename:
                raise ValueError('unsafe Electron archive path')
            if item.filename in seen or ((item.external_attr >> 16) & 0o170000) == 0o120000:
                raise ValueError('duplicate or symlink in Electron archive')
            seen.add(item.filename)
            if item.is_dir() or rel.parts[0] == 'resources' or item.filename == 'version':
                continue
            rel = Path('xjaus') if item.filename == 'electron' else rel
            rel = Path('LICENSE.electron.txt') if item.filename == 'LICENSE' else rel
            dest = app/rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(z.read(item))
            dest.chmod(0o755 if str(rel) in ('xjaus', 'chrome-sandbox', 'chrome_crashpad_handler') else 0o644)
    resources = app/'resources'
    (resources/'bin').mkdir(parents=True)
    for name, dest in [('app.asar', resources/'app.asar'), ('xjaus_backend', resources/'bin/xjaus_backend')]:
        shutil.copyfile(build/name, dest)
        dest.chmod(0o755 if name == 'xjaus_backend' else 0o644)
    src = build/'source'
    shutil.copyfile(src/'LICENSE', resources/'LICENSE')
    shutil.copyfile(src/'resources/linux/apparmor-profile-disabled', resources/'apparmor-profile')
    for size in (32, 64, 128, 256, 512):
        dest = root/f'usr/share/icons/hicolor/{size}x{size}/apps/xjaus.png'
        dest.parent.mkdir(parents=True)
        shutil.copyfile(src/f'resources/icons/{size}x{size}.png', dest)
    desktop = root/'usr/share/applications/io.github.xjaus.xjaus.desktop'
    desktop.parent.mkdir(parents=True)
    desktop.write_text('[Desktop Entry]\nName=XJAUS\nExec=/opt/XJAUS/xjaus --class=io.github.xjaus.xjaus %U\nTerminal=false\nType=Application\nIcon=xjaus\nCategories=Game;\nStartupWMClass=io.github.xjaus.xjaus\n')
    for path in root.rglob('*'):
        if path.is_dir():
            path.chmod(0o755)
    manifest = json.loads((src/'package.json').read_text())
    linux = manifest['build']['linux']
    version = manifest['version']
    commands = []

    def run(args):
        command = [str(x) for x in args]
        commands.append(command)
        subprocess.run(['unshare', '-Urn', '--', *command], check=True)

    if not a.stage_only:
        deb = out/'deb-root'
        rpm = out/'rpm-root'
        for fmt, tree in [('deb', deb), ('rpm', rpm)]:
            shutil.copytree(root, tree)
            (tree/'opt/XJAUS/resources/package-type').write_text(fmt)
        control = deb/'DEBIAN'
        control.mkdir()
        control.joinpath('control').write_text(
            f'Package: xjaus\nVersion: {version}\nArchitecture: amd64\nMaintainer: {linux["maintainer"]}\n'
            + 'Depends: '+', '.join(manifest['build']['deb']['depends'])+'\n'
            + 'Description: XJAUS desktop client\n')
        if shutil.which(a.dpkg_deb):
            run([a.dpkg_deb, '--root-owner-group', '-Zxz', '--build', deb, out/f'XJAUS-{version}-amd64.deb'])
            run([a.dpkg_deb, '--extract', out/f'XJAUS-{version}-amd64.deb', out/'deb-readback'])
            verify_tree(deb, out/'deb-readback')
        else:
            print('warning: dpkg-deb not found; DEB packaging skipped')
        files = sorted('/'+str(f.relative_to(rpm)) for f in rpm.rglob('*') if f.is_file())
        requires = ''.join('Requires: '+d+'\n' for d in manifest['build']['rpm']['depends'])
        spec = out/'xjaus.spec'
        spec.write_text(f'Name: xjaus\nVersion: {version}\nRelease: 1\nSummary: XJAUS desktop client\nLicense: GPL-3.0-only\nBuildArch: x86_64\nAutoReqProv: no\n'
            + requires + '%global __spec_install_post %{nil}\n%description\nXJAUS desktop client\n%install\n'
            + '/usr/bin/mkdir -p "%{buildroot}"\n/usr/bin/cp -a "%{_topdir}/rpm-root/." "%{buildroot}/"\n%files\n%defattr(-,root,root,-)\n'
            + '\n'.join(files)+'\n')
        run([a.rpmbuild, '--define', '_topdir '+str(out), '-bb', '--nodeps', spec])
        rpm_path = next(out.glob('RPMS/x86_64/xjaus-*.rpm')) if (out/'RPMS/x86_64').exists() else next(out.glob('RPMS/*/xjaus-*.rpm'))
        readback = out/'rpm-readback'
        readback.mkdir()
        subprocess.run('rpm2cpio '+str(rpm_path)+' | cpio --quiet -idm', cwd=readback, shell=True, check=True)
        verify_tree(rpm, readback)
    receipt = {'schema': 1, 'status': 'payload-only' if a.stage_only else 'packaged-not-runtime-qualified',
        'sourceSha': provenance['sourceSha'], 'electronSha256': a.electron_sha256,
        'payload': {str(f.relative_to(root)): {'sha256': digest(f), 'mode': oct(f.stat().st_mode & 0o777)}
                    for f in sorted(root.rglob('*')) if f.is_file()}, 'commands': commands,
        'packages': {str(f.relative_to(out)): digest(f) for f in out.rglob('*') if f.suffix in ('.deb', '.rpm')}}
    (out/'native-provenance.json').write_text(json.dumps(receipt, indent=2)+'\n')
    print(receipt['status'], len(receipt['payload']), 'payload files')


if __name__ == '__main__':
    main()
