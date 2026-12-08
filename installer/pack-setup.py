"""Pack a single offline Setup EXE with one external CAB and three metadata-only MSIs."""
import os, sys, shutil, zipfile, tempfile
from pathlib import Path

NAMES = ('payload.cab', 'LimbusAssetArchive-1.0.3-en-US-x64.msi', 'LimbusAssetArchive-1.0.3-zh-TW-x64.msi', 'LimbusAssetArchive-1.0.3-zh-CN-x64.msi')

def pack(launcher, target, cab, en, tw, cn):
    launcher, target, cab, en, tw, cn = map(Path, (launcher, target, cab, en, tw, cn))
    files = (cab, en, tw, cn)
    for i, path in enumerate(files):
        magic = b'MSCF' if i == 0 else bytes.fromhex('D0CF11E0A1B11AE1')
        with path.open('rb') as f:
            if f.read(len(magic)) != magic: raise ValueError(f'Invalid installer resource: {path}')
        if i and path.stat().st_size > 8*1024*1024: raise ValueError(f'Metadata MSI too large: {path}')
    with launcher.open('rb') as f:
        if f.read(2) != b'MZ': raise ValueError('Not a PE launcher')
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=target.stem+'-', suffix='.tmp', dir=target.parent)
    os.close(fd)
    try:
        shutil.copyfile(launcher, tmp)
        with zipfile.ZipFile(tmp, 'a', compression=zipfile.ZIP_STORED) as z:
            for name, path in zip(NAMES, files): z.write(path, name)
        with zipfile.ZipFile(tmp) as z:
            if z.namelist() != list(NAMES) or z.testzip() is not None: raise RuntimeError('Invalid setup payload')
        os.replace(tmp, target)
    finally:
        Path(tmp).unlink(missing_ok=True)
    print(target)

if __name__ == '__main__': pack(*sys.argv[1:])
