"""Build-time only: verify three localized MSI metadata databases against one shared CAB.
Uses Windows Installer's native API, no Windows SDK or third-party Python package.
"""
import argparse
import contextlib
import ctypes as C
import hashlib
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

VERSION = '1.0.3'
PRODUCT = '{848A53A0-ABF7-5224-9D9F-56C12E16CAD0}'
LANGUAGES = {'en-US': '1033', 'zh-TW': '1028', 'zh-CN': '2052'}
CABINET = 'payload.cab'


def fingerprint(source):
    source = Path(source)
    root = ET.parse(source).getroot()
    h = hashlib.sha256(source.read_bytes())
    for entry in root.iter():
        if entry.tag.rsplit('}',1)[-1] != 'File':
            continue
        name = entry.attrib['Source']
        path = source.parent / name.replace('\\', '/')
        h.update(name.encode('utf-8') + b'\0')
        with path.open('rb') as f:
            h.update(hashlib.file_digest(f, 'sha256').digest())
    return h.hexdigest()


class MSI:
    def __init__(self):
        dll = C.WinDLL('msi.dll')
        H = U = C.c_uint
        P = C.c_wchar_p
        PH = C.POINTER(H)
        I = C.c_int
        V = C.c_void_p
        def api(name, args, result=U):
            f = getattr(dll, name)
            f.argtypes = args
            f.restype = result
            setattr(self, name, f)
        api('MsiOpenDatabaseW', [P,V,PH])
        api('MsiCloseHandle', [H])
        api('MsiDatabaseOpenViewW', [H,P,PH])
        api('MsiViewExecute', [H,H])
        api('MsiViewFetch', [H,PH])
        api('MsiViewClose', [H])
        api('MsiViewModify', [H,I,H])
        api('MsiCreateRecord', [U])
        api('MsiRecordGetFieldCount', [H])
        api('MsiRecordGetStringW', [H,U,P,PH])
        api('MsiRecordIsNull', [H,U], I)
        api('MsiRecordSetStringW', [H,U,P])
        api('MsiRecordSetStreamW', [H,U,P])
        api('MsiDatabaseCommit', [H])
        api('MsiDatabaseGenerateTransformW', [H,H,P,I,I])
        api('MsiCreateTransformSummaryInfoW', [H,H,P,I,I])
        api('MsiDatabaseApplyTransformW', [H,P,I])
        api('MsiGetSummaryInformationW', [H,P,U,PH])
        api('MsiSummaryInfoSetPropertyW', [H,U,U,I,V,P])
        api('MsiSummaryInfoPersist', [H])

    @staticmethod
    def check(code, action):
        if code != 0:
            raise RuntimeError(f'{action}: Windows Installer error {code}')

    @contextlib.contextmanager
    def database(self, path, write=False):
        handle = C.c_uint()
        self.check(self.MsiOpenDatabaseW(str(Path(path).resolve()), C.c_void_p(1 if write else 0), C.byref(handle)), f'Open {path}')
        try:
            yield handle.value
        finally:
            self.MsiCloseHandle(handle.value)

    @contextlib.contextmanager
    def view(self, db, sql, execute=True):
        handle = C.c_uint()
        self.check(self.MsiDatabaseOpenViewW(db, sql, C.byref(handle)), sql)
        try:
            if execute:
                self.check(self.MsiViewExecute(handle.value, 0), sql)
            yield handle.value
        finally:
            self.MsiViewClose(handle.value)
            self.MsiCloseHandle(handle.value)

    def string(self, record, field):
        if self.MsiRecordIsNull(record, field):
            return None
        size = C.c_uint(0)
        # MSI explicitly requires a non-null one-character buffer for size queries.
        probe = C.create_unicode_buffer(1)
        rc = self.MsiRecordGetStringW(record, field, probe, C.byref(size))
        if rc not in (0, 234):
            self.check(rc, 'Get field length')
        buf = C.create_unicode_buffer(size.value + 1)
        size = C.c_uint(len(buf))
        self.check(self.MsiRecordGetStringW(record, field, buf, C.byref(size)), 'Get field text')
        return buf.value

    def query(self, db, sql):
        rows = []
        with self.view(db, sql) as view:
            while True:
                handle = C.c_uint()
                rc = self.MsiViewFetch(view, C.byref(handle))
                if rc == 259:  # ERROR_NO_MORE_ITEMS
                    break
                self.check(rc, f'Fetch {sql}')
                try:
                    rows.append(tuple(self.string(handle.value, i) for i in range(1, self.MsiRecordGetFieldCount(handle.value)+1)))
                finally:
                    self.MsiCloseHandle(handle.value)
        return rows

    def tables(self, db):
        return {row[0] for row in self.query(db, 'SELECT `Name` FROM `_Tables`')}

    def table(self, db, name):
        return sorted(self.query(db, f'SELECT * FROM `{name}`'), key=repr)

    def sql(self, db, statement):
        with self.view(db, statement):
            pass



# These must be identical in every reference database. Localization
# must never change installed files, their IDs, component identity or directories.
PAYLOAD_TABLES = ('File', 'Component', 'Directory', 'FeatureComponents', 'Media', 'MsiFileHash', 'Shortcut', 'Upgrade')
LOCALE_TABLES = ('Property','Registry','Control','Dialog','UIText','Error','ActionText','RadioButton','CheckBox','ListBox','ComboBox','ListView','TextStyle','ControlEvent','ControlCondition','EventMapping','InstallUISequence','InstallExecuteSequence','CustomAction','Feature','LaunchCondition')


def verify_identity(msi, db, culture):
    props = dict(msi.query(db, 'SELECT `Property`, `Value` FROM `Property`'))
    for k,v in {'ProductCode':PRODUCT, 'ProductVersion':VERSION, 'ProductLanguage':LANGUAGES[culture], 'UpgradeCode':'{7E34A9C1-2D8B-4EF7-BB51-2A51A68B8B1B}'}.items():
        actual = props.get(k, '')
        if actual.upper() != v.upper():
            raise RuntimeError(f'{culture}: {k}: expected {v}, got {actual}')
    registry = msi.query(db, "SELECT `Value` FROM `Registry` WHERE `Name` = 'InstallLanguage'")
    if registry != [('#'+LANGUAGES[culture],)]:
        raise RuntimeError(f'{culture}: wrong initial app language: {registry!r}')


def verify(base, tw, cn, cabinet):
    msi = MSI()
    base, tw, cn, cabinet = map(Path, (base, tw, cn, cabinet))
    if cabinet.name != CABINET or cabinet.stat().st_size < 1024:
        raise RuntimeError('Missing shared payload cabinet')
    with cabinet.open('rb') as f:
        if f.read(4) != b'MSCF':
            raise RuntimeError('Invalid cabinet header')
    with msi.database(base) as base_db:
        tables = msi.tables(base_db)
        for culture, path in [('en-US', base), ('zh-TW', tw), ('zh-CN', cn)]:
            with msi.database(path) as db:
                verify_identity(msi, db, culture)
                if msi.tables(db) != tables:
                    raise RuntimeError(f'{culture}: database schema differs')
                if msi.query(db, 'SELECT `DiskId`, `Cabinet` FROM `Media`') != [('1', CABINET)]:
                    raise RuntimeError(f'{culture}: external cabinet not configured')
                for table in PAYLOAD_TABLES:
                    if table in tables and msi.table(base_db, table) != msi.table(db, table):
                        raise RuntimeError(f'{culture}: shared payload table differs: {table}')
                if culture != 'en-US' and msi.table(db, 'Control') == msi.table(base_db, 'Control'):
                    raise RuntimeError(f'{culture}: no localized UI text found')
                if msi.query(db, 'SELECT `Name` FROM `_Storages`'):
                    raise RuntimeError(f'{culture}: unexpected embedded transform/storage')
                if CABINET in {r[0] for r in msi.query(db, 'SELECT `Name` FROM `_Streams`')}:
                    raise RuntimeError(f'{culture}: duplicate embedded cabinet')
                if path.stat().st_size > 8*1024*1024:
                    raise RuntimeError(f'{culture}: metadata MSI unexpectedly large')
                print(f'{culture}: validated metadata MSI ({path.stat().st_size:,} bytes)', flush=True)
    print(f'One shared CAB: {cabinet.stat().st_size:,} bytes', flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='command',required=True)
    f=sub.add_parser('fingerprint'); f.add_argument('source')
    u=sub.add_parser('verify')
    for name in ('base','tw','cn','cabinet'): u.add_argument(name)
    a=p.parse_args()
    if a.command=='fingerprint':
        print(fingerprint(a.source))
    else:
        if sys.platform!='win32': p.error('verify requires Windows Installer (msi.dll)')
        verify(a.base,a.tw,a.cn,a.cabinet)

if __name__=='__main__': main()
