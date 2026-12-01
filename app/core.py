import os, json, sqlite3, uuid, datetime as dt, decimal, math, re, itertools, zipfile, hashlib
from pathlib import Path
from contextlib import contextmanager
from openpyxl import load_workbook

ROOT=Path(os.environ.get('ATLAS_DATA','data')).resolve(); ROOT.mkdir(parents=True,exist_ok=True)
ENGINE=os.environ.get('ATLAS_ENGINE','duckdb')
MAX_ROWS=int(os.environ.get('ATLAS_MAX_ROWS','10000000'))
MAX_BYTES=int(os.environ.get('ATLAS_MAX_BYTES','524288000'))

def uid(): return uuid.uuid4().hex

def now(): return dt.datetime.now(dt.timezone.utc).isoformat()

def json_default(v):
    if isinstance(v,decimal.Decimal): return str(v)
    if isinstance(v,(dt.date,dt.datetime,dt.time)): return v.isoformat()
    raise TypeError(type(v).__name__)

def dump(v): return json.dumps(v,default=json_default,allow_nan=False)

def ident(s):
    if not isinstance(s,str) or not s or '\x00' in s: raise ValueError('Invalid identifier')
    return '"'+s.replace('"','""')+'"'

def store(kind,obj):
    with sqlite3.connect(ROOT/'catalog.sqlite',timeout=30) as c:
        c.execute('CREATE TABLE IF NOT EXISTS objects (kind TEXT,id TEXT,body TEXT,PRIMARY KEY(kind,id))')
        c.execute('INSERT INTO objects VALUES(?,?,?) ON CONFLICT(kind,id) DO UPDATE SET body=excluded.body',(kind,obj['id'],dump(obj)))
    return obj

def all_objects(kind):
    with sqlite3.connect(ROOT/'catalog.sqlite',timeout=30) as c:
        c.execute('CREATE TABLE IF NOT EXISTS objects (kind TEXT,id TEXT,body TEXT,PRIMARY KEY(kind,id))')
        return [json.loads(r[0]) for r in c.execute('SELECT body FROM objects WHERE kind=?',(kind,))]

def get(kind,id):
    for x in all_objects(kind):
        if x['id']==id:return x
    raise ValueError(f'{kind} not found')

def audit(user,action,resource,details=None):
    store('audit',dict(id=uid(),owner=user,action=action,resource=resource,time=now(),details=details or {}))

@contextmanager
def db(path,write=False,engine=None):
    engine=engine or ENGINE
    if engine=='duckdb':
        import duckdb
        c=duckdb.connect(str(path),read_only=not write,config={'threads':'2','memory_limit':os.environ.get('ATLAS_DUCKDB_MEMORY','1GB'),'enable_external_access':'false'})
    elif engine=='sqlite':
        c=sqlite3.connect(str(path) if write else f'file:{path}?mode=ro',uri=not write)
        if not write:c.execute('PRAGMA query_only=ON')
    else:raise ValueError('Unsupported engine')
    try:
        yield c
        if write:c.commit()
    finally:c.close()

def cell(v):
    if isinstance(v,(dt.date,dt.datetime,dt.time)):return v.isoformat()
    if isinstance(v,float) and not math.isfinite(v):raise ValueError('Non-finite numeric value')
    return v

def infer(vs):
    vs=[v for v in vs if v is not None]
    if not vs:return 'VARCHAR'
    if all(isinstance(v,bool) for v in vs):return 'BOOLEAN'
    if all(isinstance(v,int) and not isinstance(v,bool) for v in vs):return 'BIGINT'
    if all(isinstance(v,(int,float)) and not isinstance(v,bool) for v in vs):return 'DOUBLE'
    if all(isinstance(v,dt.datetime) for v in vs):return 'TIMESTAMP'
    if all(isinstance(v,dt.date) and not isinstance(v,dt.datetime) for v in vs):return 'DATE'
    return 'VARCHAR'

def convert(v,t):
    if v is None:return None
    if t=='VARCHAR':return str(cell(v))
    if t=='BIGINT' and isinstance(v,int) and not isinstance(v,bool):return v
    if t=='DOUBLE' and isinstance(v,(int,float)) and not isinstance(v,bool):return cell(v)
    if t=='BOOLEAN' and isinstance(v,bool):return v
    if t=='DATE' and isinstance(v,dt.date) and not isinstance(v,dt.datetime):return cell(v)
    if t=='TIMESTAMP' and isinstance(v,dt.datetime):return cell(v)
    raise ValueError(f'Value incompatible with {t}: check column formatting')

def ingest(file,version_id,contract=None):
    folder=ROOT/'versions'/version_id;folder.mkdir(parents=True,exist_ok=True)
    if file.stat().st_size>MAX_BYTES:raise ValueError('Upload exceeds file size limit')
    with zipfile.ZipFile(file) as z:
        if sum(x.file_size for x in z.infolist())>int(os.environ.get('ATLAS_MAX_EXPANDED','4294967296')):raise ValueError('Workbook expanded size exceeds limit')
        if any(x.flag_bits&1 for x in z.infolist()):raise ValueError('Encrypted workbook is unsupported')
    path=folder/('data.duckdb' if ENGINE=='duckdb' else 'data.sqlite')
    wb=load_workbook(file,read_only=True,data_only=True,keep_links=False)
    tables=[]; total=0
    try:
        with db(path,True) as c:
            for sheet in wb:
                it=sheet.iter_rows(values_only=True);header=next(it,())
                while header and header[-1] is None:header=header[:-1]
                if not header:raise ValueError(f'Empty sheet: {sheet.title}')
                if any(x is None or not str(x).strip() for x in header):raise ValueError(f'Blank header in {sheet.title}')
                names=[str(x).strip() for x in header]
                if len({x.casefold() for x in names})!=len(names):raise ValueError('Duplicate column names')
                sample=list(itertools.islice(it,2000))
                expected=next((t for t in (contract or []) if t['name']==sheet.title),None)
                types=[next((x['type'] for x in expected['columns'] if x['name']==n),None) if expected else None for n in names]
                types=[t or infer([r[i] for r in sample if i<len(r)]) for i,t in enumerate(types)]
                cols=[dict(name=n,type=t,comment='',notes='') for n,t in zip(names,types)]
                c.execute('CREATE TABLE '+ident(sheet.title)+' ('+', '.join(ident(n)+' '+t for n,t in zip(names,types))+')')
                rows=0; batch=[]
                def flush():
                    if not batch:return
                    if ENGINE=='duckdb':
                        import pandas as pd
                        frame=pd.DataFrame(batch,columns=names,dtype=object)
                        c.register('_atlas_batch',frame)
                        try:c.execute('INSERT INTO '+ident(sheet.title)+' SELECT * FROM _atlas_batch')
                        finally:c.unregister('_atlas_batch')
                    else:c.executemany('INSERT INTO '+ident(sheet.title)+' VALUES ('+','.join('?' for _ in names)+')',batch)
                    batch.clear()
                for r in itertools.chain(sample,it):
                    if not any(v is not None for v in r):continue
                    if any(v is not None for v in r[len(names):]):raise ValueError('Data beyond header width')
                    r=tuple(r)+(None,)*max(0,len(names)-len(r))
                    batch.append(tuple(convert(v,t) for v,t in zip(r,types)));rows+=1;total+=1
                    if total>MAX_ROWS:raise ValueError('Row limit exceeded')
                    if len(batch)>=10000:flush()
                flush()
                for col in cols:
                    k=ident(col['name']); n,distinct=c.execute(f'SELECT COUNT({k}),COUNT(DISTINCT {k}) FROM {ident(sheet.title)}').fetchone()
                    col.update(non_null=n,distinct=distinct,nulls=rows-n,unique=bool(rows and n==rows and distinct==rows))
                tables.append(dict(name=sheet.title,rows=rows,columns=cols))
    finally:wb.close()
    return dict(path=str(path),engine=ENGINE,tables=tables,rows=total)

def schema_signature(tables):return {t['name']:{c['name']:c['type'] for c in t['columns']} for t in tables}

def compare(contract,tables,previous=None):
    a,b=schema_signature(contract),schema_signature(tables); errors=[];warnings=[]
    for t in sorted(a.keys()-b.keys()):errors.append('Missing sheet: '+t)
    for t in sorted(b.keys()-a.keys()):errors.append('Unexpected sheet: '+t)
    for t in a.keys()&b.keys():
        for k in a[t].keys()-b[t].keys():errors.append(f'Missing column: {t}.{k}')
        for k in b[t].keys()-a[t].keys():errors.append(f'Unexpected column: {t}.{k}')
        for k in a[t].keys()&b[t].keys():
            if a[t][k]!=b[t][k]:errors.append(f'Type changed: {t}.{k}')
    for t in tables:
        p=next((x for x in (previous or []) if x['name']==t['name']),None)
        if p and p['rows'] and abs(t['rows']-p['rows'])/p['rows']>.5:warnings.append(f'{t["name"]}: row count changed by more than 50%')
        if p:
            for c in t['columns']:
                old=next((x for x in p['columns'] if x['name']==c['name']),None)
                if old and t['rows'] and p['rows'] and c['nulls']/t['rows']-old['nulls']/p['rows']>.1:warnings.append(f'{t["name"]}.{c["name"]}: null ratio increased')
    return dict(errors=errors,warnings=warnings)

def table(v,name):
    for t in v['tables']:
        if t['name']==name:return t
    raise ValueError('Unknown table: '+str(name))

def column(v,t,name):
    for c in table(v,t)['columns']:
        if c['name']==name:return c
    raise ValueError('Unknown column: '+str(name))

def relation(v,j):
    l,r=j['left_table'],j['right_table'];lk,rk=j['left_column'],j['right_column']
    lc,rc=column(v,l,lk),column(v,r,rk)
    if l==r or lc['type']!=rc['type']:raise ValueError('Join requires distinct tables and compatible key types')
    if v.get('source_id'):raise ValueError('Remote join validation is not enabled in this release')
    L,R,K,J=map(ident,(l,r,lk,rk))
    with db(v['path'],engine=v['engine']) as c:
        x=c.execute(f'''WITH a AS (SELECT {K} k, COUNT(*) n FROM {L} GROUP BY {K}), b AS (SELECT {J} k, COUNT(*) n FROM {R} GROUP BY {J}) SELECT COALESCE(SUM(a.n),0),COALESCE(SUM(a.n*COALESCE(b.n,1)),0),COALESCE(SUM(CASE WHEN b.n IS NULL THEN a.n ELSE 0 END),0) FROM a LEFT JOIN b ON a.k=b.k''').fetchone()
        dup=c.execute(f'SELECT COUNT(*) FROM (SELECT {J} FROM {R} WHERE {J} IS NOT NULL GROUP BY {J} HAVING COUNT(*)>1) q').fetchone()[0]
    n,out,miss=map(int,x);return dict(original_rows=n,joined_rows=out,unmatched_rows=miss,match_rate=(n-miss)/n if n else 0,right_duplicate_keys=dup,passed=(dup==0 and out==n and n>0 and miss<n))

def candidate_relations(v):
    if v.get('source_id'):return []
    pairs=[]; attempts=0
    for a,b in itertools.permutations(v['tables'],2):
        for x,y in itertools.product(a['columns'],b['columns']):
            if x['type']!=y['type'] or not y.get('unique') or not re.search(r'(^id$|_id$|_ref$|_key$)',x['name'],re.I):continue
            if not re.search(r'(^id$|_id$|_ref$|_key$)',y['name'],re.I):continue
            j=dict(left_table=a['name'],right_table=b['name'],left_column=x['name'],right_column=y['name'])
            attempts+=1
            if attempts>60:return pairs
            try:e=relation(v,j)
            except ValueError:continue
            if e['passed'] and e['match_rate']>=.5:pairs.append(dict(**j,evidence=e,status='CANDIDATE'))
            if len(pairs)>=30:return pairs
    return pairs
