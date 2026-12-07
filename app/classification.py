"""Container-first classification for Limbus Asset Archive."""
import json, re, os, xml.etree.ElementTree as ET
from collections import defaultdict, OrderedDict
from pathlib import Path, PurePosixPath

def norm(s):
    return str(s or '').replace('\\','/').strip('/')

def segments(s):
    return [x for x in norm(s).split('/') if x]

def safe_segment(s):
    s=re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',s).strip(' .')[:64].rstrip(' .') or '_'
    if s.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}:s='_'+s
    return s

def category_safe(s):
    parts=segments(s)
    if not parts or parts[0] not in ('Images','Video','Audio','Unclassified') or any(x in ('.','..') or x!=safe_segment(x) for x in parts):
        raise ValueError('Invalid classification category / 分類路徑無效: '+str(s))
    return '/'.join(parts)

TYPES={'image':{'sprite','texture2d'},'video':{'videoclip','movietexture'},'audio':{'audioclip','fmod'}}

class Classifier:
    def __init__(self,data):
        if data.get('schema_version')!=1:raise ValueError('Unsupported rule schema / 不支援的分類規則版本')
        self.rules=[];self.names=[]
        self.keep_suffix=bool(data.get('preserve_relative_container_suffix',True))
        for r in data['rules']:
            prefix=norm(r['container_prefix'])+'/'
            if not prefix.lower().startswith('assets/'):raise ValueError('Invalid container prefix: '+prefix)
            self.rules.append((prefix.lower(),category_safe(r['category']),set(x.lower() for x in r['types'])))
        for r in data.get('filename_rules',[]):
            self.names.append((re.compile(r['regex'],re.I),category_safe(r['category']),set(r['kinds'])))
    def classify(self,kind,filename,container='',typ='',export_path=''):
        typ=typ.lower()
        types={typ} if typ else TYPES.get(kind,set())
        types=types & TYPES.get(kind,set())
        # A missing XML match may still be recovered from containerFull export path.
        source=norm(container)
        if not source:
            path=norm(export_path)
            found=re.search(r'(?:^|/)assets/',path,re.I)
            if found:source=path[found.start():].lstrip('/')
        source_lower=source.lower()
        for prefix,cat,allowed in self.rules:
            if source_lower.startswith(prefix) and types & allowed:
                suffix=source[len(prefix):]
                parts=segments(suffix)
                # XML container ends at original file/prefab. For export paths,
                # drop the output name and a possible trailing container filename.
                parts=parts[:-1]
                if not container and parts and '.' in parts[-1]:parts.pop()
                return cat, '/'.join(safe_segment(p) for p in parts if p not in ('.','..')) if self.keep_suffix else ''
        for pattern,cat,kinds in self.names:
            if kind in kinds and pattern.search(filename+' / '+export_path):return cat,''
        return 'Unclassified/'+{'image':'Images','audio':'Audio','video':'Video'}.get(kind,'Other'),''

def metadata_index(paths):
    out=defaultdict(list)
    for path in paths:
        try:
            for _,el in ET.iterparse(path,events=('end',)):
                if el.tag.rsplit('}',1)[-1]!='Asset':continue
                r={k:el.findtext(k,default='') for k in ('Name','Container','Type','PathID','Source')}
                if r['PathID']:out[r['PathID']].append(r)
                el.clear()
        except (OSError,ET.ParseError) as e:
            print('Metadata XML skipped / 略過索引:',path,e,flush=True)
    return out

def lookup(index,export_path,kind):
    p=PurePosixPath(norm(export_path));stem=p.stem
    m=re.search(r'_(-?\d+)$',stem)
    # Prefer the full trailing integer, then support a numeric collision suffix.
    ids=[]
    if m:ids.append(m.group(1))
    m2=re.search(r'_(-?\d+)_\d+$',stem)
    if m2 and m2.group(1) not in ids:ids.append(m2.group(1))
    candidates=[r for i in ids for r in index.get(i,[]) if r['Type'].lower() in TYPES.get(kind,set())]
    if not candidates:return {}
    if len(candidates)>1:
        # A PathID is only unique within a serialized file, not globally.
        # Resolve multiple candidates with the exported container path if possible.
        ep=norm(export_path).lower()
        exact=[r for r in candidates if r['Container'] and (norm(r['Container']).lower()+'/' in ep or norm(r['Container']).rsplit('/',1)[0].lower()+'/' in ep)]
        if exact:candidates=exact
    if len(candidates)>1:
        named=[r for r in candidates if stem.lower().startswith(r['Name'].lower()+'_') and r['Name']]
        if named:candidates=named
    keys={(r['Container'].lower(),r['Type'],r['PathID'],r['Name'],r['Source']) for r in candidates}
    # Identical duplicate records can safely share metadata; ambiguous records cannot.
    return candidates[0] if len(keys)==1 else {}

class LogIndexes:
    def __init__(self,root):
        self.root=root;self.cache=OrderedDict()
    def for_alias(self,run,origin):
        if not re.fullmatch(r'\d{8}-\d{6}-[0-9a-f]{6}',run or ''):return {}
        m=re.search(r' \| batch '+re.escape(run)+r'/(\d{5})$',origin or '')
        batch=m.group(1) if m else None
        key=(run,batch)
        if key not in self.cache:
            folder=self.root/'logs'/run
            self.cache[key]=metadata_index(folder.glob((batch+'-*.xml') if batch else '*-*.xml'))
            if len(self.cache)>3:self.cache.popitem(last=False)
        self.cache.move_to_end(key)
        return self.cache[key]
