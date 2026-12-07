"""Limbus Asset Archive: local-only orchestration and media preview."""
import csv, hashlib, json, os, re, secrets, shutil, sqlite3, struct, subprocess, sys, threading, time, uuid
from pathlib import Path
BASE=Path(__file__).resolve().parent
os.environ['DOTNET_ROOT']=str(BASE/'runtime')
os.environ['DOTNET_ROOT_X64']=str(BASE/'runtime')
CONFIG=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'CrossingDead'/'LimbusAssetArchive'/'config.json'
VERSION='0.3.3'

PNG=b'\x89PNG\r\n\x1a\n'
AUDIO={'.wav','.ogg','.mp3','.m4a','.flac','.aac','.opus'}
VIDEO={'.mp4','.webm','.mov','.m4v','.avi','.mkv','.ogv','.mpeg','.mpg','.wmv'}
STATE={'running':False,'message':'Ready / 就緒','done':0,'total':0,'errors':0,'added':0,'logs':[]}
LOCK=threading.RLock(); STOP=threading.Event(); PROC=None; LIB=None

def update(**kw):
    with LOCK: STATE.update(kw)
def log(s):
    s=str(s).strip()
    if not s:return
    with LOCK:
        STATE['logs']=(STATE['logs']+[s])[-200:]
    print(s,flush=True)
def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    return h.hexdigest()
def inside(p,root):
    return p==root or root in p.parents
def connect(root):
    db=sqlite3.connect(root/'archive.sqlite3',timeout=30)
    db.execute('PRAGMA journal_mode=WAL'); db.execute('PRAGMA foreign_keys=ON')
    db.executescript('''CREATE TABLE IF NOT EXISTS assets(hash TEXT PRIMARY KEY, path TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL, bytes INTEGER, width INTEGER, height INTEGER, created TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS aliases(hash TEXT REFERENCES assets(hash), name TEXT, origin TEXT, run TEXT, UNIQUE(hash,name,origin));
    CREATE TABLE IF NOT EXISTS jobs(key TEXT PRIMARY KEY, fingerprint TEXT, completed TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE INDEX IF NOT EXISTS aliases_hash ON aliases(hash); CREATE INDEX IF NOT EXISTS assets_kind ON assets(kind);''')
    return db

def media_info(p):
    with p.open('rb') as f: h=f.read(32)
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
def ingest(db,root,folder,origin,run):
    n=0; rejected=0
    for p in folder.rglob('*'):
        if not p.is_file() or p.is_symlink():continue
        try:
            m=media_info(p)
            if not m:
                if p.suffix.lower() in {'.dat','.tex','.png','.jpg','.tga','.bmp','.fsb'}:rejected+=1; log(f'Unconverted / 未知格式：{p.name}')
                continue
            kind,ext,w,h=m; sha=digest(p); existing=db.execute('SELECT path FROM assets WHERE hash=?',(sha,)).fetchone()
            rel=existing[0] if existing else f'media/{kind}/{sha[:2]}/{safe_name(p.stem)}__{sha}{ext}'
            dest=root/rel
            if not dest.exists():
                dest.parent.mkdir(parents=True,exist_ok=True); temp=dest.with_suffix(dest.suffix+'.tmp'); shutil.copyfile(p,temp); os.replace(temp,dest)
            if not existing:
                db.execute('INSERT INTO assets(hash,path,name,kind,bytes,width,height) VALUES(?,?,?,?,?,?,?)',(sha,rel,p.stem+ext,kind,p.stat().st_size,w,h)); n+=1
            db.execute('INSERT OR IGNORE INTO aliases(hash,name,origin,run) VALUES(?,?,?,?)',(sha,p.relative_to(folder).as_posix(),origin,run))
        except (OSError,ValueError) as e:rejected+=1;log(f'Index failed / 索引失敗 {p}: {e}')
    db.commit()
    with LOCK:STATE['added']+=n
    return n,rejected

def execute(args,logfile):
    global PROC
    log('Running / 執行：'+subprocess.list2cmdline([str(x) for x in args]))
    errors=False
    with logfile.open('a',encoding='utf-8') as f:
        with LOCK:
            if STOP.is_set():return -1,True
            PROC=subprocess.Popen([str(x) for x in args],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,encoding='utf-8',errors='replace',cwd=str(Path(args[0]).parent) if Path(args[0]).is_absolute() else str(BASE),creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            for line in PROC.stdout:
                f.write(line);f.flush();log(line)
                if re.search(r'\b(error|exception|failed|failure)\b',line,re.I) and not re.search(r'\b0\s+(errors?|failed)\b|\b(errors?|failed)\s*[:=]\s*0\b',line,re.I):errors=True
            rc=PROC.wait()
        finally:
            with LOCK:PROC=None
    return rc,errors

def backend(value,default):
    p=Path(os.path.expandvars(value)).expanduser() if value else BASE/'tools'
    if p.is_dir():
        hits=sorted(p.rglob(default));p=hits[0] if hits else p/default
    if not p.is_file():raise ValueError(f'Backend not found / 找不到後端：{p}')
    return p.resolve()
def fingerprint(paths,config):
    h=hashlib.sha256(config.encode())
    for p in sorted(paths,key=str):
        s=p.stat();h.update(str(p).encode('utf-8'));h.update(f'|{s.st_size}|{s.st_mtime_ns}\n'.encode())
    return h.hexdigest()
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

def worker(c,root,sources,exe,vgm):
    global LIB
    run=time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6]; logdir=root/'logs'/run; logdir.mkdir(parents=True,exist_ok=True)
    scratch=root/'_work'/run;scratch.mkdir(parents=True,exist_ok=True)
    try:
        with connect(root) as db:
            jobs=[];unity_cfg=json.dumps({k:c[k] for k in ['unity','images','video','audio','cache_batch','batch']},sort_keys=True)
            if exe:unity_cfg+=str(exe)+str(exe.stat().st_mtime_ns)
            for src in sources:
                if STOP.is_set():break
                log(f'Scanning / 掃描：{src}'); files=snapshot(src); cached=[p for p in files if p.name=='__data']; banks=[p for p in files if p.suffix.lower() in {'.bank','.fsb'}]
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
            for idx,(kind,src,files,key,cfg) in enumerate(jobs,1):
                if STOP.is_set():break
                update(message=f'{kind} {idx}/{len(jobs)}',done=idx-1)
                work=scratch/f'{idx:05d}';out=work/'out';cache=work/'temp';out.mkdir(parents=True);cache.mkdir()
                try:
                    fp=fingerprint(files,cfg); old=db.execute('SELECT fingerprint FROM jobs WHERE key=?',(key,)).fetchone()
                    if old and old[0]==fp and not c['force'] and not c['test']:
                        log(f'Skipping unchanged batch / 跳過未變更批次 {idx}');continue
                    origin=str(src)
                    if kind=='cache':
                        stage=work/'input';stage.mkdir();mapping={}
                        for p in files:
                            if STOP.is_set():break
                            name=hashlib.sha256(str(p.relative_to(src)).encode()).hexdigest()+'.bundle';dest=stage/name
                            try:os.link(p,dest)
                            except OSError:shutil.copyfile(p,dest)
                            mapping[name]=str(p)
                        (logdir/f'{idx:05d}-sources.json').write_text(json.dumps(mapping,ensure_ascii=False,indent=2),encoding='utf-8');origin=f'{src} | batch {run}/{idx:05d}';source=stage
                    else:source=src
                    if STOP.is_set():break
                    if kind=='bank':args=[str(vgm),'-i','-S','0','-o',str(out/(safe_name(src.stem)+'_?04s.wav')),str(src)]
                    else:args=command_unity(exe,source,out,cache,c)
                    rc,err=execute(args,logdir/f'{idx:05d}.log')
                    if STOP.is_set():break
                    # Preserve backend XML asset-list sidecars for source / PathID auditing.
                    for x in out.rglob('*.xml'):
                        dest=logdir/f'{idx:05d}-{safe_name(x.stem)}.xml';shutil.copyfile(x,dest)
                    n,rejected=ingest(db,root,out,origin,run)
                    if rc or err or rejected:
                        with LOCK:STATE['errors']+=1
                        log(f'Batch {idx}: errors/unconverted items (exit={rc}); successful output retained, retry next time. / 有錯誤，保留成功結果。')
                    elif not c['test']:
                        db.execute('INSERT OR REPLACE INTO jobs(key,fingerprint) VALUES(?,?)',(key,fp));db.commit()
                    log(f'Batch {idx}: {n} unique assets added / 新增 {n} 個素材')
                except Exception as e:
                    with LOCK:STATE['errors']+=1
                    log(f'Batch {idx} failed / 批次失敗：{e}')
                finally:
                    shutil.rmtree(work,ignore_errors=True);update(done=idx)
            update(message='Stopped / 已停止' if STOP.is_set() else 'Finished with warnings / 完成（請檢查錯誤與日誌）' if STATE['errors'] else 'Finished / 完成')
    except Exception as e:log(f'Job failed / 工作失敗：{e}');update(message='Failed / 失敗',errors=STATE['errors']+1)
    finally:
        shutil.rmtree(scratch,ignore_errors=True);update(running=False)

def default_config():
    home=Path.home();cache=home/'AppData/LocalLow/Unity/ProjectMoon_LimbusCompany';game=''
    for drive in [Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'Steam',Path('D:/SteamLibrary'),Path('E:/SteamLibrary'),Path('C:/SteamLibrary')]:
        p=drive/'steamapps/common/Limbus Company'
        if p.is_dir():game=str(p);break
    c=dict(cache=str(cache) if cache.exists() else '',game=game,output=str(home/'LimbusAssetArchive'),studio='',vgm='',unity='6000.3.12f1',images=True,video=True,audio=True,banks=True,disk=True,force=False,test=True,cache_batch=True,tasks=2,batch=64)
    try:c.update(json.loads(CONFIG.read_text(encoding='utf-8')))
    except (OSError,ValueError):pass
    return c

def library(root):
    global LIB
    p=Path(os.path.expandvars(root)).expanduser().resolve()
    if not (p/'archive.sqlite3').is_file():raise ValueError('No archive database found / 此資料夾尚未建立素材庫，請先執行提取。')
    LIB=p;return p

def query_assets(root,q,kind,page,limit):
    with connect(root) as db:
        db.row_factory=sqlite3.Row
        sql=' FROM assets a WHERE 1=1';args=[]
        if kind in {'image','audio','video'}:sql+=' AND kind=?';args.append(kind)
        if q:
            sql+=' AND (a.name LIKE ? OR a.hash LIKE ? OR EXISTS(SELECT 1 FROM aliases b WHERE b.hash=a.hash AND (b.name LIKE ? OR b.origin LIKE ?)))';args.extend(['%'+q+'%']*4)
        total=db.execute('SELECT count(*)'+sql,args).fetchone()[0]
        rows=db.execute('SELECT a.*'+sql+' ORDER BY name,hash LIMIT ? OFFSET ?',args+[limit,(page-1)*limit]).fetchall()
        return {'total':total,'root':str(root),'items':[dict(r) for r in rows]}

