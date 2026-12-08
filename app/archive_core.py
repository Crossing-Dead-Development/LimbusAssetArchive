"""Limbus Asset Archive: local-only orchestration and media preview."""
import csv, hashlib, json, os, re, secrets, shutil, sqlite3, struct, subprocess, sys, threading, time, uuid
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
BASE=Path(__file__).resolve().parent
os.environ['DOTNET_ROOT']=str(BASE/'runtime')
os.environ['DOTNET_ROOT_X64']=str(BASE/'runtime')
CONFIG=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'CrossingDead'/'LimbusAssetArchive'/'config.json'
VERSION='1.0.3'
from classification import Classifier, metadata_index, lookup, LogIndexes, safe_segment

PNG=b'\x89PNG\r\n\x1a\n'
AUDIO={'.wav','.ogg','.mp3','.m4a','.flac','.aac','.opus'}
VIDEO={'.mp4','.webm','.mov','.m4v','.avi','.mkv','.ogv','.mpeg','.mpg','.wmv'}
STATE={'running':False,'message':'Ready / 就緒','done':0,'total':0,'errors':0,'added':0,'logs':[]}
LOCK=threading.RLock(); STOP=threading.Event(); PROCS=set(); LIB=None

def update(**kw):
    with LOCK: STATE.update(kw)
def log(s):
    s=str(s).strip()
    if not s:return
    with LOCK:
        STATE['logs']=(STATE['logs']+[s])[-200:]
    print(s,flush=True)
# Progress is an estimate, not a byte-exact measure of decoder work.
PROGRESS={}
def progress_begin(mode='extract'):
    with LOCK:
        PROGRESS.clear()
        PROGRESS.update(start=time.monotonic(),finish=None,mode=mode,jobs={},lanes={},skipped=0,finished=0)
        STATE.update(running=True,reorganizing=(mode=='classify'),message='Starting',done=0,total=0,errors=0,added=0,logs=[])
def progress_finish():
    with LOCK:
        if PROGRESS:PROGRESS['finish']=time.monotonic()
        STATE.update(running=False,reorganizing=False)
def progress_plan(entries,fast):
    now=time.monotonic()
    with LOCK:
        PROGRESS['jobs']={idx:[max(1,weight),0.0,('bank' if fast and kind=='bank' else 'unity' if fast else 'serial'),'queued','',0,0] for idx,kind,weight in entries}
        PROGRESS['lanes']={v[2]:now for v in PROGRESS['jobs'].values()}
        PROGRESS['started_lanes']=set()
def job_progress(idx,fraction,stage,detail='',count=0,total=0):
    with LOCK:
        j=PROGRESS.get('jobs',{}).get(idx)
        if j is not None:
            if j[3]=='queued':
                lane=j[2]
                if lane not in PROGRESS['started_lanes']:
                    PROGRESS['started_lanes'].add(lane);PROGRESS['lanes'][lane]=time.monotonic()
            j[1]=max(j[1],min(1.0,max(0.0,fraction)))
            j[3:]=[stage,detail,count,total]
def progress_snapshot():
    with LOCK:
        s=dict(STATE)
        if not PROGRESS:return dict(s,elapsed=0,eta=None,fraction=None,active=[],skipped=0)
        now=PROGRESS.get('finish') or time.monotonic()
        elapsed=max(0,now-PROGRESS['start'])
        jobs=list(PROGRESS['jobs'].values())
        skipped=PROGRESS['skipped']
        fraction=None;eta=None;active=[]
        if PROGRESS['mode']=='classify':
            if s['total']:
                fraction=min(1,s['done']/s['total'])
                if fraction>=0.01 and elapsed>=5:eta=elapsed*(1-fraction)/fraction
        elif jobs:
            total=sum(j[0] for j in jobs)
            fraction=sum(j[0]*j[1] for j in jobs)/total
            estimates=[]
            for lane,started in PROGRESS['lanes'].items():
                js=[j for j in jobs if j[2]==lane]
                remaining=sum(j[0]*(1-j[1]) for j in js)
                completed=sum(j[0]*j[1] for j in js)
                dt=now-started
                if remaining<=0:estimates.append(0)
                elif dt>=5 and completed>=sum(j[0] for j in js)*0.015:
                    estimates.append(dt*remaining/completed)
                else:estimates.append(None)
            if estimates and all(x is not None for x in estimates):eta=max(estimates)
            active=[(j[2],j[3],j[4],j[5],j[6]) for j in jobs if j[3] not in ('queued','done','failed','skipped','stopped')]
        elif (s['total'] and s['done']==s['total']) or (not s['running'] and s['message'].startswith('Finished')):fraction=1.0;eta=0
        if not s['running']:eta=None
        return dict(s,elapsed=elapsed,eta=eta,fraction=fraction,active=active,skipped=skipped)

def parse_backend_progress(line,kind,callback):
    if not callback:return
    if kind!='bank':
        m=re.search(r'Exported\s*\[(\d+)\s*/\s*(\d+)\]',line,re.I)
        if m:
            a,b=map(int,m.groups())
            if b:callback(.38+.45*min(1,a/b),'export','',a,b)
            return
        m=re.search(r'\[(\d{1,3})%\]',line)
        if m:callback(.12+.26*min(100,int(m.group(1)))/100,'load','')
        elif 'Finished exporting' in line:callback(.83,'metadata','')

def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    return h.hexdigest()
def inside(p,root):
    return p==root or root in p.parents
class ArchiveConnection(sqlite3.Connection):
    def __exit__(self,*exc):
        try:return super().__exit__(*exc)
        finally:self.close()

def connect(root, **kwargs):
    db=sqlite3.connect(root/'archive.sqlite3',timeout=30,factory=ArchiveConnection,**kwargs)
    db.execute('PRAGMA journal_mode=WAL'); db.execute('PRAGMA foreign_keys=ON')
    db.executescript('''CREATE TABLE IF NOT EXISTS assets(hash TEXT PRIMARY KEY, path TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL, bytes INTEGER, width INTEGER, height INTEGER, created TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS aliases(hash TEXT REFERENCES assets(hash), name TEXT, origin TEXT, run TEXT, UNIQUE(hash,name,origin));
    CREATE TABLE IF NOT EXISTS jobs(key TEXT PRIMARY KEY, fingerprint TEXT, completed TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE INDEX IF NOT EXISTS aliases_hash ON aliases(hash); CREATE INDEX IF NOT EXISTS assets_kind ON assets(kind);
    CREATE INDEX IF NOT EXISTS assets_name_hash ON assets(name,hash); CREATE INDEX IF NOT EXISTS assets_kind_name_hash ON assets(kind,name,hash);''')
    # Existing libraries migrate in-place; old hashes/jobs remain unchanged.
    db.execute('BEGIN IMMEDIATE')
    for table, columns in {
        'assets':{'category':"TEXT NOT NULL DEFAULT 'Unclassified'"},
        'aliases':{'category':"TEXT NOT NULL DEFAULT 'Unclassified'",'container':"TEXT NOT NULL DEFAULT ''",'asset_type':"TEXT NOT NULL DEFAULT ''",'path_id':"TEXT NOT NULL DEFAULT ''",'source':"TEXT NOT NULL DEFAULT ''"}
    }.items():
        existing={r[1] for r in db.execute('PRAGMA table_info('+table+')')}
        for name,definition in columns.items():
            if name not in existing:db.execute(f'ALTER TABLE {table} ADD COLUMN {name} {definition}')
    db.execute('CREATE INDEX IF NOT EXISTS assets_category_name ON assets(category,name,hash)')
    db.execute('CREATE INDEX IF NOT EXISTS aliases_category_hash ON aliases(category,hash)')
    db.execute('CREATE TABLE IF NOT EXISTS favorites(hash TEXT PRIMARY KEY REFERENCES assets(hash) ON DELETE CASCADE, added TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)')
    db.commit()
    return db

def media_info(p,h=None):
    if h is None:
        with p.open('rb') as f:h=f.read(32)
    ext=p.suffix.lower()
    if h.startswith(PNG) and len(h)>=24 and h[12:16]==b'IHDR':
        w,ht=struct.unpack('>II',h[16:24]); return 'image','.png',w,ht
    if h.startswith(b'RIFF') and h[8:12]==b'WAVE':return 'audio','.wav',None,None
    if h.startswith(b'OggS'):return ('video','.ogv',None,None) if ext=='.ogv' else ('audio','.ogg',None,None)
    if len(h)>=12 and h[4:8]==b'ftyp':return ('audio','.m4a',None,None) if ext in {'.m4a','.aac'} else ('video',ext if ext in {'.mp4','.mov','.m4v'} else '.mp4',None,None)
    if h.startswith(b'\x1aE\xdf\xa3'):return 'video',ext if ext in {'.webm','.mkv'} else '.mkv',None,None
    if ext in AUDIO and not (ext=='.wav'):return 'audio',ext,None,None
    if ext in VIDEO:return 'video',ext,None,None
    return None

def safe_name(s):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',s).strip(' .')[:64] or 'asset'
def rules_path():
    target=CONFIG.with_name('classification-rules.json')
    if not target.exists():
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(BASE/'classification-default.json',target)
    return target

def load_classifier():
    return Classifier(json.loads(rules_path().read_text(encoding='utf-8-sig')))

def classified_rel(root,kind,filename,sha,ext,category,suffix,enabled=True):
    name=safe_segment(Path(filename).stem)+'__'+sha+ext
    if not enabled:return f'media/{kind}/{sha[:2]}/{name}'
    rel='/'.join(x for x in ('media',category,suffix,name) if x)
    # Guard classic Windows path limits (GDI+ also has path restrictions).
    if len(str(root/rel))>=245:rel=f'media/{category}/{sha[:2]}/{name}'
    if len(str(root/rel))>=245:rel=f'media/{category}/{sha[:2]}/{sha}{ext}'
    if len(str(root/rel))>=245:rel=f'media/{category.split("/")[0]}/{sha[:2]}/{sha}{ext}'
    return rel

def checked_path(root,rel):
    p=root/rel
    if not inside(p.resolve(),root.resolve()):raise ValueError('Unsafe archive path / 不安全的素材路徑')
    return p

def store_file(src,dest,sha,link=False):
    if dest.exists():
        # Recovery after an interrupted migration: never replace unrelated files.
        if digest(dest)!=sha:raise ValueError('Destination hash mismatch / 目的地雜湊不符：'+str(dest))
        return
    dest.parent.mkdir(parents=True,exist_ok=True)
    if link:
        try:os.link(src,dest);return
        except OSError:pass
    temp=dest.with_name(dest.name+'.tmp-'+uuid.uuid4().hex[:8])
    try:
        shutil.copyfile(src,temp);os.replace(temp,dest)
    finally:
        if temp.exists():temp.unlink()

def prepare_ingest(folder,origin,classifier,index,callback=None,candidates=None):
    # Read/validate/hash and classify outside the single SQLite writer lock.
    if candidates is None:candidates=[p for p in folder.rglob('*') if p.is_file() and not p.is_symlink() and p.suffix.lower() not in ('.xml','.json','.log')]
    prepared=[];rejected=0;total=len(candidates)
    for i,p in enumerate(candidates,1):
        if STOP.is_set():break
        try:
            with p.open('rb') as f:
                head=f.read(32);m=media_info(p,head)
                if not m:
                    if p.suffix.lower() in {'.dat','.tex','.png','.jpg','.tga','.bmp','.fsb'}:rejected+=1;log(f'Unconverted / 未知格式：{p.name}')
                    continue
                h=hashlib.sha256(head);size=len(head)
                for buf in iter(lambda:f.read(1024*1024),b''):
                    if STOP.is_set():break
                    h.update(buf);size+=len(buf)
                if STOP.is_set():break
            kind,ext,w,ht=m;sha=h.hexdigest();exported=p.relative_to(folder).as_posix()
            meta=lookup(index,exported,kind)
            cat,suffix=classifier.classify(kind,p.stem,meta.get('Container',''),meta.get('Type',''),exported+' / '+origin if kind=='audio' else exported)
            prepared.append((p,kind,ext,w,ht,size,sha,exported,meta,cat,suffix))
        except (OSError,ValueError) as e:
            rejected+=1;log(f'Index failed / 索引失敗 {p}: {e}')
        finally:
            if callback and (i%32==0 or i==total):callback(.85+.10*i/max(1,total),'hash','',i,total)
    return prepared,rejected

def ingest(db,root,folder,origin,run,move=False,classifier=None,enabled=True,index=None,prepared=None,callback=None):
    classifier=classifier or load_classifier()
    if prepared is None:
        if index is None:index=metadata_index(folder.rglob('*.xml'))
        prepared=prepare_ingest(folder,origin,classifier,index,callback)
    rows,rejected=prepared;n=0
    # Bulk-fetch paths, retaining same-batch duplicate detection. SQLite's
    # portable parameter limit is respected even with older embedded builds.
    existing_paths={}
    hashes=list(dict.fromkeys(row[6] for row in rows))
    for start in range(0,len(hashes),800):
        if STOP.is_set():break
        chunk=hashes[start:start+800]
        existing_paths.update(db.execute('SELECT hash,path FROM assets WHERE hash IN ('+','.join('?' for _ in chunk)+')',chunk))
    aliases=[];new_assets=[]
    for i,(p,kind,ext,w,h,size,sha,exported,meta,cat,suffix) in enumerate(rows,1):
        if STOP.is_set():break
        try:
            existing=existing_paths.get(sha)
            rel=existing if existing else classified_rel(root,kind,p.name,sha,ext,cat,suffix,enabled)
            dest=checked_path(root,rel)
            if not dest.exists():store_file(p,dest,sha,link=move)
            if not existing:
                new_assets.append((sha,rel,p.stem+ext,kind,size,w,h,cat));n+=1;existing_paths[sha]=rel
            aliases.append((sha,exported,origin,run,cat,meta.get('Container',''),meta.get('Type',''),meta.get('PathID',''),meta.get('Source','')))
        except (OSError,ValueError) as e:rejected+=1;log(f'Index failed / 索引失敗 {p}: {e}')
        if callback and (i%32==0 or i==len(rows)):callback(.96+.03*i/max(1,len(rows)),'index','',i,len(rows))
    # Keep the actual SQLite write transaction short: all file placement is done.
    db.executemany('INSERT INTO assets(hash,path,name,kind,bytes,width,height,category) VALUES(?,?,?,?,?,?,?,?)',new_assets)
    db.executemany("""INSERT INTO aliases(hash,name,origin,run,category,container,asset_type,path_id,source)
                VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(hash,name,origin) DO UPDATE SET
                category=excluded.category,container=CASE WHEN excluded.container<>'' THEN excluded.container ELSE aliases.container END,
                asset_type=CASE WHEN excluded.asset_type<>'' THEN excluded.asset_type ELSE aliases.asset_type END,
                path_id=CASE WHEN excluded.path_id<>'' THEN excluded.path_id ELSE aliases.path_id END,
                source=CASE WHEN excluded.source<>'' THEN excluded.source ELSE aliases.source END""",
                aliases)
    db.commit()
    with LOCK:STATE['added']+=n
    return n,rejected

def reclassify(root,classifier=None):
    """Reclassify old assets using saved aliases and batch XML, no game extraction."""
    classifier=classifier or load_classifier()
    indexes=LogIndexes(root)
    # Copy/link first, commit updated paths, then remove old files. If interrupted
    # between steps, an extra copy may remain, but indexed content remains readable.
    with connect(root) as db:
        total=db.execute('SELECT count(*) FROM assets').fetchone()[0]
        update(total=total)
        last=0;done=0;moved=0;errors=0
        while not STOP.is_set():
            rows=db.execute('SELECT rowid,hash,path,name,kind FROM assets WHERE rowid>? ORDER BY rowid LIMIT 200',(last,)).fetchall()
            if not rows:break
            cleanup=[]
            for rowid,sha,oldrel,name,kind in rows:
                if STOP.is_set():break
                last=rowid
                try:
                    aliases=db.execute('SELECT rowid,name,origin,run,container,asset_type,path_id,source FROM aliases WHERE hash=? ORDER BY rowid',(sha,)).fetchall()
                    choices=[]
                    for aid,exported,origin,run,container,typ,pid,source in aliases:
                        if not container:
                            meta=lookup(indexes.for_alias(run,origin),exported,kind)
                            container=meta.get('Container','');typ=meta.get('Type','') or typ;pid=meta.get('PathID','') or pid;source=meta.get('Source','') or source
                        cat,suffix=classifier.classify(kind,Path(exported).stem,container,typ,exported+' / '+origin if kind=='audio' else exported)
                        choices.append((cat,suffix,bool(container)))
                        db.execute('UPDATE aliases SET category=?,container=?,asset_type=?,path_id=?,source=? WHERE rowid=?',(cat,container,typ,pid,source,aid))
                    # Prefer a matching actual container over a filename guess.
                    choices.sort(key=lambda x:(x[0].startswith('Unclassified'),not x[2]))
                    cat,suffix,_=choices[0] if choices else (*classifier.classify(kind,name),False)
                    old=checked_path(root,oldrel)
                    rel=classified_rel(root,kind,name,sha,old.suffix,cat,suffix)
                    dest=checked_path(root,rel)
                    if old!=dest:
                        store_file(old,dest,sha,link=True)
                        cleanup.append((old,dest));moved+=1
                    elif not old.is_file():raise OSError('Missing asset: '+str(old))
                    db.execute('UPDATE assets SET path=?,category=? WHERE hash=?',(rel,cat,sha))
                except (OSError,ValueError) as e:
                    errors+=1;log(f'Reclassify failed / 重新分類失敗 {name}: {e}')
                done+=1
                if done%20==0:update(done=done,added=moved,errors=errors,message=f"{done}/{total}")
            db.commit()
            for old,dest in cleanup:
                # Only remove an old path after its new path is committed.
                try:
                    if old.exists() and dest.exists():old.unlink()
                except OSError as e:
                    log(f'Old copy retained / 保留舊檔：{old}: {e}')
            update(done=done,added=moved,errors=errors,message=f'{done}/{total}')
        update(message='Stopped / 已停止' if STOP.is_set() else 'Classification finished with warnings / 分類完成（有錯誤）' if errors else 'Classification finished / 分類完成')
    log(f'Classification / 分類: {done}/{total}, moved / 移動 {moved}, errors / 錯誤 {errors}')

def execute(args,logfile,kind="",callback=None):
    log('Running / 執行：'+subprocess.list2cmdline([str(x) for x in args]))
    errors=False;pending=[];last=time.monotonic();last_progress=0.0
    with logfile.open('a',encoding='utf-8',buffering=65536) as f:
        with LOCK:
            if STOP.is_set():return -1,True
            proc=subprocess.Popen([str(x) for x in args],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,encoding='utf-8',errors='replace',cwd=str(Path(args[0]).parent) if Path(args[0]).is_absolute() else str(BASE),creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            PROCS.add(proc)
        try:
            for line in proc.stdout:
                f.write(line);s=line.strip()
                if s:
                    is_progress=bool(re.match(r'^\s*(?:Exported\s*\[|\[\d{1,3}%\])',s,re.I))
                    now=time.monotonic()
                    if not is_progress or now-last_progress>=0.2:
                        parse_backend_progress(s,kind,callback)
                        pending.append(s)
                        if is_progress:last_progress=now
                if len(pending)>=32 or time.monotonic()-last>=0.2:
                    with LOCK:STATE['logs']=(STATE['logs']+pending)[-200:]
                    pending=[];last=time.monotonic()
                if re.search(r'\b(error|exception|failed|failure)\b',line,re.I) and not re.search(r'\b0\s+(errors?|failed)\b|\b(errors?|failed)\s*[:=]\s*0\b',line,re.I):errors=True
            rc=proc.wait()
        finally:
            with LOCK:
                STATE['logs']=(STATE['logs']+pending)[-200:]
                PROCS.discard(proc)
    return rc,errors

def cancel():
    STOP.set()
    with LOCK:
        for proc in list(PROCS):
            if proc.poll() is None:
                try:proc.terminate()
                except OSError:pass

def backend(value,default):
    p=Path(os.path.expandvars(value)).expanduser() if value else BASE/'tools'
    if p.is_dir():
        hits=sorted(p.rglob(default));p=hits[0] if hits else p/default
    if not p.is_file():raise ValueError(f'Backend not found / 找不到後端：{p}')
    return p.resolve()
def fingerprint(paths,config,with_weight=False):
    h=hashlib.sha256(config.encode());weight=0
    for p in sorted(paths,key=str):
        s=p.stat();h.update(str(p).encode('utf-8'));h.update(f'|{s.st_size}|{s.st_mtime_ns}\n'.encode())
        weight+=max(s.st_size,1024*1024)
    return (h.hexdigest(),weight) if with_weight else h.hexdigest()
def snapshot(p):
    if p.is_file():return [p]
    return [x for x in p.rglob('*') if x.is_file() and not x.is_symlink()]
def command_unity(exe,src,out,cache,c):
    types=[]
    if c['images']:types+=['tex2d','sprite']
    if c['video']:types+=['video','movieTexture']
    if c['audio']:types+=['audio']
    args=[str(exe),str(src),'-m','export','-t',','.join(types),'-g','containerFull','-f','assetName_pathID','--image-format','png','--audio-format','wav','--sprite-cropping','spriteRect','--unity-version',c['unity'],'--max-export-tasks',str(c['tasks']),'--log-output','console','--export-asset-list','xml','--cache-dir',str(cache),'-o',str(out)]
    if c['disk']:args+=['--decompress-to-disk']
    return args

def jobkey(*parts):return hashlib.sha256('\0'.join(map(str,parts)).encode()).hexdigest()
def validate(c):
    c=dict(c);c['unity']=str(c.get('unity','6000.3.12f1')).strip()
    if not re.fullmatch(r'\d+\.\d+\.\d+[abfp]\d+',c['unity']):raise ValueError('Invalid Unity version / Unity 版本格式不正確')
    for k in ['images','video','audio','banks','disk','force','test','cache_batch']:c[k]=bool(c.get(k))
    c['fast']=bool(c.get('fast',True));c['classify']=bool(c.get('classify',True))
    c['tasks']=max(1,min(int(c.get('tasks',2)),os.cpu_count() or 1));c['batch']=max(1,min(int(c.get('batch',64)),256))
    if not any(c[k] for k in ['images','video','audio','banks']):raise ValueError('Select at least one asset type / 至少選擇一種資源')
    if not str(c.get('output','')).strip():raise ValueError('Select output folder / 請輸入輸出資料夾')
    root=Path(os.path.expandvars(c['output'])).expanduser().resolve();sources=[]
    for field in ['cache','game']:
        if str(c.get(field,'')).strip():
            p=Path(os.path.expandvars(c[field])).expanduser().resolve()
            if not p.is_dir():raise ValueError(f'Source not found / 來源不存在：{p}')
            if inside(root,p) or inside(p,root):raise ValueError('Source and output must not overlap / 輸出與來源資料夾不得互相包含')
            if p not in sources:sources.append(p)
    if not sources:raise ValueError('Select at least one source / 請至少提供一個來源資料夾')
    root.mkdir(parents=True,exist_ok=True)
    exe=backend(c.get('studio',''),'AssetStudioModCLI.exe') if any(c[k] for k in ['images','video','audio']) else None
    vgm=backend(c.get('vgm',''),'vgmstream-cli.exe') if c['banks'] else None
    return c,root,sources,exe,vgm

def available_memory():
    if os.name!='nt':return 0
    try:
        import ctypes
        class MS(ctypes.Structure):
            _fields_=[('length',ctypes.c_uint32),('load',ctypes.c_uint32)]+[(name,ctypes.c_uint64) for name in ('total','avail','page_total','page_avail','virtual_total','virtual_avail','extended')]
        st=MS();st.length=ctypes.sizeof(st)
        return st.avail if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)) else 0
    except Exception:return 0

def worker(c,root,sources,exe,vgm):
    global LIB
    if not PROGRESS or PROGRESS.get('finish') is not None:progress_begin()
    run=time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6]; logdir=root/'logs'/run; logdir.mkdir(parents=True,exist_ok=True)
    scratch=root/'_work'/run;scratch.mkdir(parents=True,exist_ok=True)
    try:
        classifier=load_classifier()
        with connect(root,check_same_thread=False) as db:
            jobs=[];unity_cfg=json.dumps({k:c[k] for k in ['unity','images','video','audio','cache_batch','batch']},sort_keys=True)
            if exe:unity_cfg+=str(exe)+str(exe.stat().st_mtime_ns)
            for src in sources:
                if STOP.is_set():break
                update(message='Scanning sources / 掃描來源');log(f'Scanning / 掃描：{src}'); files=snapshot(src); cached=[p for p in files if p.name=='__data']; banks=[p for p in files if p.suffix.lower() in {'.bank','.fsb'}]
                if exe:
                    # Fixed hash buckets keep batch membership stable when new bundles arrive.
                    if cached and c['cache_batch']:
                        groups={}
                        for p in cached:
                            bucket=hashlib.sha256(str(p.relative_to(src)).encode()).hexdigest()[:1];groups.setdefault(bucket,[]).append(p)
                        for bucket,ps in sorted(groups.items()):
                            ps=sorted(ps,key=str)
                            for i in range(0,len(ps),c['batch']):
                                chunk=ps[i:i+c['batch']];jobs.append(('cache',src,chunk,jobkey('cache',src,bucket,i,unity_cfg),unity_cfg))
                    else:
                        jobs.append(('unity',src,files,jobkey('unity',src,unity_cfg),unity_cfg))
                if vgm:
                    for p in banks:
                        if p.name.lower().endswith('.strings.bank'):continue
                        cfg=str(vgm)+str(vgm.stat().st_mtime_ns);jobs.append(('bank',p,[p],jobkey('bank',p,cfg),cfg))
            if c['test']:
                sample=[]
                for kind in ['cache','unity','bank']:
                    j=next((j for j in jobs if j[0]==kind),None)
                    if j:
                        if kind=='cache':j=(kind,j[1],j[2][:3],jobkey('test',j[3]),j[4])
                        elif kind=='unity':
                            data=next((p for p in j[2] if p.name=='__data' or p.suffix.lower() in {'.bundle','.assets'}),None)
                            if data:j=('single',data,[data],jobkey('test',j[3]),j[4])
                            else:continue
                        sample.append(j)
                jobs=sample
            update(total=len(jobs));log(f'{len(jobs)} batches / 共 {len(jobs)} 個工作批次。')
            # Preserve stable batch identities and old fingerprints. Only execution scheduling changes.
            writer=threading.Lock()
            cpus=os.cpu_count() or 1
            fast=c.get('fast',True) and not c['test']
            unity_workers=1
            # Avoid running several memory-intensive Unity parsers on low-RAM systems.
            memory=available_memory()
            if fast and cpus>=8 and ((c['disk'] and memory>=12*1024**3) or memory>=24*1024**3):
                unity_workers=2
            bank_workers=(3 if cpus>=12 and memory>=12*1024**3 else 2) if fast and cpus>=4 else 1
            opts=dict(c)
            opts['tasks']=max(1,min(12 if memory>=24*1024**3 else 8, max(1,cpus//unity_workers))) if fast else min(2,cpus)
            if fast:log(f'Fast / 高速: Unity {unity_workers} × {opts["tasks"]} threads; FMOD {bank_workers}')
            # Check all incremental fingerprints in one connection before scheduling.
            update(message='Checking incremental batches / 檢查增量批次')
            known=dict(db.execute('SELECT key,fingerprint FROM jobs')) if not c['force'] and not c['test'] else {}
            entries=[];plan=[];skipped=0;preflight_errors=0
            for idx,(kind,src,files,key,cfg) in enumerate(jobs,1):
                if STOP.is_set():break
                try:
                    fp,weight=fingerprint(files,cfg,True)
                    if known.get(key)==fp:
                        skipped+=1
                        continue
                    entries.append((idx,(kind,src,files,key,cfg),fp))
                    plan.append((idx,kind,weight))
                except OSError as e:
                    preflight_errors+=1;log(f'Batch {idx} fingerprint failed / 指紋失敗: {e}')
            with LOCK:
                PROGRESS['skipped']=skipped
                STATE['done']=skipped+preflight_errors
                STATE['errors']+=preflight_errors
            progress_plan(plan,fast)
            if fast:
                weights={idx:weight for idx,kind,weight in plan}
                entries.sort(key=lambda entry: -weights[entry[0]])
            log(f'{skipped} unchanged batches skipped / 跳過 {skipped} 個未變更批次')
            def process(entry):
                idx,(kind,src,files,key,cfg),fp=entry
                if STOP.is_set():return
                def report(fraction,stage,detail='',count=0,total=0):
                    job_progress(idx,fraction,stage,detail or f'#{idx}',count,total)
                report(0,'stage')
                work=scratch/f'{idx:05d}';out=work/'out';cache=work/'temp'
                success=False;completed=False
                try:
                    out.mkdir(parents=True);cache.mkdir()
                    origin=str(src)
                    if kind=='cache':
                        stage=work/'input';stage.mkdir();mapping={}
                        for i,p in enumerate(files,1):
                            if STOP.is_set():return
                            name=hashlib.sha256(str(p.relative_to(src)).encode()).hexdigest()+'.bundle';dest=stage/name
                            try:os.link(p,dest)
                            except OSError:shutil.copyfile(p,dest)
                            mapping[name]=str(p)
                            if i%8==0 or i==len(files):report(.12*i/max(1,len(files)),'stage','',i,len(files))
                        (logdir/f'{idx:05d}-sources.json').write_text(json.dumps(mapping,ensure_ascii=False,indent=2),encoding='utf-8');origin=f'{src} | batch {run}/{idx:05d}';source=stage
                    else:source=src
                    if STOP.is_set():return
                    if kind=='bank':args=[str(vgm),'-i','-S','0','-o',str(out/(safe_name(src.stem)+'_?04s.wav')),str(src)]
                    else:args=command_unity(exe,source,out,cache,opts)
                    report(.12,'decode' if kind=='bank' else 'load')
                    rc,err=execute(args,logdir/f'{idx:05d}.log',kind,report)
                    report(.83,'metadata')
                    if STOP.is_set():return
                    # Enumerate output files once, sharing the result for XML and media.
                    extracted=[p for p in out.rglob('*') if p.is_file() and not p.is_symlink()]
                    xmls=[p for p in extracted if p.suffix.lower()=='.xml']
                    candidates=[p for p in extracted if p.suffix.lower() not in ('.xml','.json','.log')]
                    for x in xmls:
                        dest=logdir/f'{idx:05d}-{safe_name(x.stem)}.xml';shutil.copyfile(x,dest)
                    index=metadata_index(xmls)
                    report(.85,'hash')
                    prepared=prepare_ingest(out,origin,classifier,index,report,candidates)
                    if STOP.is_set():return
                    report(.95,'wait')
                    with writer:
                        if STOP.is_set():return
                        try:
                            n,rejected=ingest(db,root,out,origin,run,move=True,classifier=classifier,enabled=c.get('classify',True),index=index,prepared=prepared,callback=report)
                            if not (rc or err or rejected) and not c['test'] and not STOP.is_set():
                                db.execute('INSERT OR REPLACE INTO jobs(key,fingerprint) VALUES(?,?)',(key,fp));db.commit()
                        except BaseException:
                            db.rollback();raise
                    if rc or err or rejected:
                        with LOCK:STATE['errors']+=1
                        log(f'Batch {idx}: errors/unconverted items (exit={rc}); successful output retained, retry next time. / 有錯誤，保留成功結果。')
                    completed=not STOP.is_set();success=not (rc or err or rejected)
                    log(f'Batch {idx}: {n} unique assets added / 新增 {n} 個素材')
                except Exception as e:
                    completed=not STOP.is_set()
                    with LOCK:STATE['errors']+=1
                    log(f'Batch {idx} failed / 批次失敗：{e}')
                finally:
                    shutil.rmtree(work,ignore_errors=True)
                    if completed:
                        report(1,'done' if success else 'failed')
                        with LOCK:
                            STATE['done']+=1
                            STATE['message']=f"{STATE['done']}/{len(jobs)}"
                    else:
                        report(0,'stopped')
            if fast:
                # Separate lanes keep long Unity operations from blocking FMOD extraction.
                with ThreadPoolExecutor(max_workers=unity_workers) as unity_pool, ThreadPoolExecutor(max_workers=bank_workers) as bank_pool:
                    futures=[(bank_pool if entry[1][0]=='bank' else unity_pool).submit(process,entry) for entry in entries]
                    for future in as_completed(futures):future.result()
            else:
                for entry in entries:
                    if STOP.is_set():break
                    process(entry)
            update(message='Stopped / 已停止' if STOP.is_set() else 'Finished with warnings / 完成（請檢查錯誤與日誌）' if STATE['errors'] else 'Finished / 完成')
    except Exception as e:log(f'Job failed / 工作失敗：{e}');update(message='Failed / 失敗',errors=STATE['errors']+1)
    finally:
        shutil.rmtree(scratch,ignore_errors=True);progress_finish()

def default_config():
    home=Path.home();cache=home/'AppData/LocalLow/Unity/ProjectMoon_LimbusCompany';game=''
    for drive in [Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'Steam',Path('D:/SteamLibrary'),Path('E:/SteamLibrary'),Path('C:/SteamLibrary')]:
        p=drive/'steamapps/common/Limbus Company'
        if p.is_dir():game=str(p);break
    c=dict(cache=str(cache) if cache.exists() else '',game=game,output=str(home/'LimbusAssetArchive'),studio='',vgm='',unity='6000.3.12f1',images=True,video=True,audio=True,banks=True,disk=True,force=False,test=True,cache_batch=True,tasks=2,batch=64,fast=True,classify=True)
    try:c.update(json.loads(CONFIG.read_text(encoding='utf-8')))
    except (OSError,ValueError):pass
    return c

def library(root):
    global LIB
    p=Path(os.path.expandvars(root)).expanduser().resolve()
    if not (p/'archive.sqlite3').is_file():raise ValueError('No archive database found / 此資料夾尚未建立素材庫，請先執行提取。')
    LIB=p;return p

def ensure_preview_schema(root):
    # Modern archives are opened read-only; only older schemas need migration.
    with closing(_read_connection(root)) as db:
        assets={r[1] for r in db.execute('PRAGMA table_info(assets)')}
        aliases={r[1] for r in db.execute('PRAGMA table_info(aliases)')}
        favorites=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='favorites'").fetchone()
    if not favorites or 'category' not in assets or not {'category','container','asset_type','path_id','source'}<=aliases:
        with connect(root):pass

def _read_connection(root, **kwargs):
    db=sqlite3.connect((root/'archive.sqlite3').resolve().as_uri()+'?mode=ro',uri=True,timeout=10,**kwargs)
    db.row_factory=sqlite3.Row
    return db

# Bounded result cache: one ordered hash list per active filter, at most two
# lists of 120,000 entries. Large results fall back to indexed SQL paging.
RESULT_CAP=120000

def _query_assets_db(db,q,kind,page,limit,category='',counts=None,favorites_only=False,results=None):
    sql=' FROM assets a WHERE 1=1';args=[]
    if favorites_only:sql+=' AND a.hash IN (SELECT hash FROM favorites)'
    if kind in {'image','audio','video'}:sql+=' AND a.kind=?';args.append(kind)
    if category:
        # '/' followed by any suffix is the binary range [category+'/', category+'0').
        # UNION preserves alias membership without counting one asset twice.
        sql+=' AND a.hash IN (SELECT hash FROM assets WHERE category=? OR (category>=? AND category<?) UNION SELECT hash FROM aliases WHERE category=? OR (category>=? AND category<?))'
        args += [category,category+'/',category+'0']*2
    if q:
        if not category and not favorites_only:
            # Broad text searches scan each source table once, rather than random alias lookups.
            sql+=' AND a.hash IN (SELECT hash FROM assets WHERE name LIKE ? OR hash LIKE ? OR category LIKE ? UNION SELECT hash FROM aliases WHERE name LIKE ? OR origin LIKE ? OR container LIKE ? OR category LIKE ?)'
        else:
            sql+=' AND (a.name LIKE ? OR a.hash LIKE ? OR a.category LIKE ? OR EXISTS(SELECT 1 FROM aliases b WHERE b.hash=a.hash AND (b.name LIKE ? OR b.origin LIKE ? OR b.container LIKE ? OR b.category LIKE ?)))'
        args.extend(['%'+q+'%']*7)
    key=(q,kind,category,favorites_only)
    hashes=None
    if results is not None and (q or category or favorites_only):
        if key in results:
            hashes=results.pop(key);results[key]=hashes
        else:
            found=[r[0] for r in db.execute('SELECT a.hash'+sql+' ORDER BY a.name,a.hash LIMIT ?',args+[RESULT_CAP+1])]
            hashes=found if len(found)<=RESULT_CAP else None
            if len(results)>=2:results.pop(next(iter(results)))
            results[key]=hashes
    if hashes is not None:
        total=len(hashes)
    elif counts is not None and key in counts:
        total=counts[key]
    else:
        total=db.execute('SELECT count(*)'+sql,args).fetchone()[0]
    if counts is not None:
        if len(counts)>=64 and key not in counts:counts.pop(next(iter(counts)))
        counts[key]=total
    page=max(1,min(int(page),max(1,(total+limit-1)//limit)))
    offset=(page-1)*limit
    if hashes is None:
        # Read only indexed keys while skipping previous pages; fetch full rows
        # and favorite flags for this page's (at most 100) assets.
        keys=[r[0] for r in db.execute('SELECT a.hash'+sql+' ORDER BY a.name,a.hash LIMIT ? OFFSET ?',args+[limit,offset])]
    else:keys=hashes[offset:offset+limit]
    by_hash={}
    for start in range(0,len(keys),500):
        chunk=keys[start:start+500]
        rows=db.execute('SELECT a.*, EXISTS(SELECT 1 FROM favorites fav WHERE fav.hash=a.hash) AS favorite FROM assets a WHERE a.hash IN ('+','.join('?' for _ in chunk)+')',chunk)
        by_hash.update((r['hash'],dict(r)) for r in rows)
    return {'total':total,'page':page,'items':[by_hash[h] for h in keys if h in by_hash]}

def query_assets(root,q,kind,page,limit,category='',favorites_only=False):
    ensure_preview_schema(root)
    with closing(_read_connection(root)) as db:
        db.execute('BEGIN')
        return dict(_query_assets_db(db,q,kind,page,limit,category,favorites_only=favorites_only),root=str(root))

def set_favorite(root,sha,value):
    # Schema migration is performed by the Preview loader before selection.
    with sqlite3.connect(root/'archive.sqlite3',timeout=5,factory=ArchiveConnection) as db:
        db.execute('PRAGMA foreign_keys=ON')
        if value:db.execute('INSERT OR IGNORE INTO favorites(hash) VALUES(?)',(sha,))
        else:db.execute('DELETE FROM favorites WHERE hash=?',(sha,))
    return bool(value)

def asset_aliases(root,sha):
    with closing(_read_connection(root)) as db:
        return [tuple(r) for r in db.execute("SELECT name,origin || CASE WHEN container<>'' THEN ' | ' || container || ' | ' || asset_type || ' | PathID ' || path_id || ' | ' || source ELSE '' END FROM aliases WHERE hash=? LIMIT 30",(sha,)).fetchall()]

def _categories_db(db):
    vals=db.execute('SELECT DISTINCT category FROM assets UNION SELECT DISTINCT category FROM aliases').fetchall()
    result=set()
    for (v,) in vals:
        if not v:continue
        parts=v.split('/')
        result.update('/'.join(parts[:i]) for i in range(1,len(parts)+1))
    return sorted(result,key=str.casefold)

def categories(root):
    with closing(_read_connection(root)) as db:
        return _categories_db(db)

class PreviewReader:
    """One connection used by the page worker only; close after executor shutdown."""
    def __init__(self):
        self.db=None; self.root=None; self.identity=None
        self.version=None; self.counts={}; self.results={}; self.category_list=None
    def invalidate(self):
        self.counts.clear();self.results.clear();self.category_list=None
    def close(self):
        if self.db is not None:self.db.close()
        self.db=None;self.root=None;self.identity=None;self.version=None
        self.invalidate()
    def read(self,root,q,kind,page,limit,category='',cancelled=lambda:False,force=False,favorites_only=False):
        root=Path(root)
        st=(root/'archive.sqlite3').stat()
        identity=(st.st_dev,st.st_ino)
        if self.root!=root or self.identity!=identity:
            self.close()
            self.db=_read_connection(root,check_same_thread=False)
            self.root=root;self.identity=identity
        db=self.db
        db.set_progress_handler(lambda: int(cancelled()), 2000)
        try:
            if force:self.invalidate()
            for attempt in range(2):
                if cancelled():raise InterruptedError()
                version=db.execute('PRAGMA data_version').fetchone()[0]
                if version!=self.version:
                    self.invalidate();self.version=version
                db.execute('BEGIN')
                try:
                    data=_query_assets_db(db,q,kind,page,limit,category,self.counts,favorites_only,self.results)
                    if self.category_list is None:self.category_list=_categories_db(db)
                    data.update(root=str(root),categories=list(self.category_list))
                finally:
                    db.rollback()
                after=db.execute('PRAGMA data_version').fetchone()[0]
                if after==version:return data
                self.invalidate();self.version=after
            return data
        except BaseException:
            self.invalidate()
            raise
        finally:
            db.set_progress_handler(None,0)
