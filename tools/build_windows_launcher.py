"""Build the self-contained Windows GUI launcher using Python and a Go toolchain. No external Go packages."""
import argparse
import hashlib
import json
from pathlib import Path
import os
import stat
import struct
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'tools/windows_launcher'
FILES = ['Install-PeakCutRU.ps1', 'ru_common.ps1', 'manifest.json', 'peakcut-ru.patch', 'previous-ru.patch', 'upgrade-ru.patch','previous-v012-ru.patch','upgrade-v012-ru.patch','previous-v013-ru.patch','upgrade-v013-ru.patch','previous-v020-ru.patch','upgrade-v020-ru.patch','previous-v021-ru.patch','upgrade-v021-ru.patch','previous-v022-ru.patch','upgrade-v022-ru.patch','previous-v030-ru.patch','upgrade-v030-ru.patch','previous-v031-ru.patch','upgrade-v031-ru.patch','previous-v040-ru.patch','upgrade-v040-ru.patch','previous-v050-ru.patch','upgrade-v050-ru.patch','previous-v060-ru.patch','upgrade-v060-ru.patch','previous-v070-ru.patch','upgrade-v070-ru.patch']

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def write_manifest_resource():
    """One AMD64 COFF .rsrc section with RT_MANIFEST; no external resource compiler."""
    xml = (SOURCE / 'app.manifest').read_bytes()
    directory = lambda: struct.pack('<IIHHHH', 0, 0, 0, 0, 0, 1)
    resource = (directory() + struct.pack('<II', 24, 0x80000000 | 24)
                + directory() + struct.pack('<II', 1, 0x80000000 | 48)
                + directory() + struct.pack('<II', 0, 72)
                + struct.pack('<IIII', 88, len(xml), 65001, 0) + xml)
    resource += bytes((-len(resource)) % 4)
    relocation_offset = 60 + len(resource)
    symbol_offset = relocation_offset + 10
    header = struct.pack('<HHIIIHH', 0x8664, 1, 0, symbol_offset, 1, 0, 0)
    section = struct.pack('<8sIIIIIIHHI', b'.rsrc', 0, 0, len(resource), 60,
                          relocation_offset, 0, 1, 0, 0x40000040)
    relocation = struct.pack('<IIH', 72, 0, 3)  # IMAGE_REL_AMD64_ADDR32NB
    symbol = struct.pack('<8sIhHBB', b'.rsrc', 0, 1, 0, 3, 0)
    (SOURCE / 'manifest_windows_amd64.syso').write_bytes(header + section + resource + relocation + symbol + struct.pack('<I', 4))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--go', default='go')
    parser.add_argument('--output', type=Path, default=ROOT / 'downloads/PeakCutRU-Setup.exe')
    args = parser.parse_args()
    manifest = json.loads((ROOT / 'manifest.json').read_text())
    for name,key in [('peakcut-ru.patch','patch_sha256'),('previous-ru.patch','previous_patch_sha256'),('upgrade-ru.patch','upgrade_patch_sha256'),('previous-v012-ru.patch','previous_v012_sha256'),('upgrade-v012-ru.patch','upgrade_v012_sha256'),('previous-v013-ru.patch','previous_v013_sha256'),('upgrade-v013-ru.patch','upgrade_v013_sha256'),('previous-v020-ru.patch','previous_v020_sha256'),('upgrade-v020-ru.patch','upgrade_v020_sha256'),('previous-v021-ru.patch','previous_v021_sha256'),('upgrade-v021-ru.patch','upgrade_v021_sha256'),('previous-v022-ru.patch','previous_v022_sha256'),('upgrade-v022-ru.patch','upgrade_v022_sha256'),('previous-v030-ru.patch','previous_v030_sha256'),('upgrade-v030-ru.patch','upgrade_v030_sha256'),('previous-v031-ru.patch','previous_v031_sha256'),('upgrade-v031-ru.patch','upgrade_v031_sha256'),('previous-v040-ru.patch','previous_v040_sha256'),('upgrade-v040-ru.patch','upgrade_v040_sha256'),('previous-v050-ru.patch','previous_v050_sha256'),('upgrade-v050-ru.patch','upgrade_v050_sha256'),('previous-v060-ru.patch','previous_v060_sha256'),('upgrade-v060-ru.patch','upgrade_v060_sha256'),('previous-v070-ru.patch','previous_v070_sha256'),('upgrade-v070-ru.patch','upgrade_v070_sha256')]:
        assert sha(ROOT / name) == manifest[key], 'Patch checksum mismatch: '+name
    assert (ROOT / FILES[0]).read_bytes() == (ROOT / 'tools/install_ru.ps1').read_bytes()
    assert (ROOT / FILES[1]).read_bytes() == (ROOT / 'tools/ru_common.ps1').read_bytes()
    payload = SOURCE / 'payload.zip'
    with zipfile.ZipFile(payload, 'w') as archive:
        for name in FILES:
            info = zipfile.ZipInfo(name, (2026, 12, 1, 0, 0, 0))
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, (ROOT / name).read_bytes(), compresslevel=9)
    write_manifest_resource()
    env = {**os.environ, 'GOTOOLCHAIN': 'local', 'GOENV': 'off'}
    version = subprocess.check_output([args.go, 'version'], env=env, text=True).strip()
    subprocess.run([args.go, 'test', './...'], cwd=SOURCE, env={**env, 'GOOS': '', 'GOARCH': ''}, check=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    flags = f'-H=windowsgui -s -w -X main.payloadSHA={sha(payload)}'
    subprocess.run([args.go, 'build', '-trimpath', '-buildvcs=false', '-ldflags', flags,
                    '-o', str(args.output.resolve()), '.'], cwd=SOURCE,
                   env={**env, 'GOOS': 'windows', 'GOARCH': 'amd64', 'CGO_ENABLED': '0'}, check=True)
    exe = args.output.read_bytes()
    pe = struct.unpack_from('<I', exe, 0x3c)[0]
    assert exe[:2] == b'MZ' and exe[pe:pe+4] == b'PE\0\0'
    assert struct.unpack_from('<H', exe, pe+4)[0] == 0x8664, 'Expected Windows x64'
    assert struct.unpack_from('<H', exe, pe+24+68)[0] == 2, 'Expected GUI subsystem'
    assert payload.read_bytes() in exe, 'Payload missing from executable'
    assert sha(payload).encode('ascii') in exe, 'Pinned payload hash missing from executable'
    digest = sha(args.output)
    args.output.with_suffix('.exe.sha256').write_text(digest+'  '+args.output.name+'\n')
    # Follow the actual PE resource directory to the manifest, rather than searching arbitrary bytes.
    section_count = struct.unpack_from('<H', exe, pe+6)[0]
    sections = pe+24+struct.unpack_from('<H', exe, pe+20)[0]
    def file_offset(rva):
        for i in range(section_count):
            vs, va, size, ptr = struct.unpack_from('<IIII', exe, sections+40*i+8)
            if va <= rva < va+max(vs, size):
                return ptr+rva-va
        raise AssertionError('Unmapped resource RVA')
    resource_rva = struct.unpack_from('<I', exe, pe+24+112+16)[0]
    resource = file_offset(resource_rva)
    kind, entry = struct.unpack_from('<II', exe, resource+16)
    assert kind == 24 and entry & 0x80000000
    name, entry = struct.unpack_from('<II', exe, resource+(entry & 0x7fffffff)+16)
    assert name == 1 and entry & 0x80000000
    language, entry = struct.unpack_from('<II', exe, resource+(entry & 0x7fffffff)+16)
    assert not entry & 0x80000000
    xml_rva, xml_size = struct.unpack_from('<II', exe, resource+entry)
    xml_offset = file_offset(xml_rva)
    assert b'level="asInvoker"' in exe[xml_offset:xml_offset+xml_size], 'Manifest missing or invalid'
    sources = sorted(SOURCE.glob('*.go')) + sorted(SOURCE.glob('*.ps1')) + [SOURCE / 'go.mod', SOURCE / 'app.manifest', SOURCE / 'NOTICE.txt', Path(__file__).resolve()] + [ROOT / name for name in FILES]
    report = {'compiler': version, 'architecture': 'windows/amd64', 'subsystem': 'GUI',
              'bytes': len(exe), 'exe_sha256': digest, 'payload_sha256': sha(payload),
              'source_hashes': {p.relative_to(ROOT).as_posix(): sha(p) for p in sources},
              'checks': ['Go core tests passed', 'Windows amd64 build succeeded', 'PE GUI headers verified', 'asInvoker manifest embedded'],
              'limitation': 'Native Windows execution, winget, UAC and shortcuts were not exercised on this Linux builder.'}
    args.output.with_suffix('.exe.build.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps(report, ensure_ascii=False, indent=2))

if __name__ == '__main__':
    main()
