import secrets, shutil, tempfile, re, hashlib, hmac
import asyncio
from fastapi import FastAPI, UploadFile, File, Form, Depends, HTTPException, Request
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from .core import *
from .query import execute, compile_query
from .ai import make_plan, notes, mode
from . import connectors

app=FastAPI(title='Atlas Studio',version='0.1.0')
security=HTTPBasic(auto_error=False)
mutation_lock=asyncio.Lock()
@app.middleware('http')
async def serialized_mutations(request:Request,call_next):
    # Local single-worker transactional boundary; production needs database transactions.
    if request.method in ('POST','PATCH','DELETE') and not request.url.path.endswith('/query'):
        async with mutation_lock:response=await call_next(request)
    else:response=await call_next(request)
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Cache-Control']='no-store'
    response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'"
    return response

def user(request:Request,credentials:HTTPBasicCredentials=Depends(security)):
    users=dict(x.split(':',1) for x in os.environ.get('ATLAS_USERS','admin:atlas-demo,viewer:viewer-demo').split(',') if ':' in x)
    if credentials and hmac.compare_digest(users.get(credentials.username,'\0'),credentials.password):return credentials.username
    if os.environ.get('ATLAS_DEMO_MODE','false').lower()=='true':
        view=request.headers.get('X-Atlas-View-As','admin').lower()
        if view in ('admin','business'):
            return 'admin' if view=='admin' else 'viewer'
    raise HTTPException(401,'Authentication required',headers={'WWW-Authenticate':'Basic'})
    return credentials.username

def owned(kind,id,u,edit=False):
    o=get(kind,id)
    if not edit and os.environ.get('ATLAS_DEMO_MODE','false').lower()=='true' and u=='viewer' and o['owner']=='admin':return o
    if o['owner']!=u and (edit or u not in o.get('shared',[])):raise HTTPException(403,'Access denied')
    return o

def file_hash(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def public(o):return {k:v for k,v in o.items() if k not in ('path','config')}

def ver(d,vid=None):
    vid=vid or d.get('latest')
    if vid not in d['versions']:raise ValueError('Version does not belong to dataset')
    v=get('version',vid)
    if v['status']!='PUBLISHED':raise ValueError('Version is not published')
    # Overlay approved notes without modifying the data snapshot.
    for t in v['tables']:
        for c in t['columns']:
            n=d.get('notes',{}).get(t['name']+'\u001f'+c['name'],{})
            c['notes']=n.get('approved',c.get('notes',''))
    return v

def check_widgets(v,widgets,run=True):
    if not isinstance(widgets,list) or not 1<=len(widgets)<=50:raise ValueError('Between 1 and 50 widgets required')
    ids=set(); results=[]
    for w in widgets:
        if not isinstance(w,dict):raise ValueError('Invalid widget')
        w.setdefault('id',uid());w.setdefault('visible',True)
        if not isinstance(w['id'],str) or w['id'] in ids:raise ValueError('Duplicate or invalid widget ID')
        ids.add(w['id'])
        if not isinstance(w.get('title'),str) or not w['title'].strip():raise ValueError('Widget title required')
        ev=relation(v,w['join']) if w.get('join') else None
        r=execute(v,w) if run else None
        results.append(dict(widget_id=w['id'],status='PASSED',relationship=ev,preview=r['rows'][:5] if r else []))
        if not run:compile_query(v,w)
    return results

@app.exception_handler(ValueError)
async def bad(req,exc):return JSONResponse({'detail':str(exc)},400)
@app.exception_handler(KeyError)
async def missing(req,exc):return JSONResponse({'detail':'Required configuration field is missing'},400)
@app.exception_handler(Exception)
async def generic(req,exc):return JSONResponse({'detail':'Operation failed. Check server logs and configuration.'},500)

@app.get('/api/session')
def session(u=Depends(user)):return dict(user=u,engine=ENGINE,ai_mode=mode())
@app.get('/api/datasets')
def datasets(u=Depends(user)):return [public(d) for d in all_objects('dataset') if d['owner']==u or u in d.get('shared',[]) or (os.environ.get('ATLAS_DEMO_MODE','false').lower()=='true' and u=='viewer' and d['owner']=='admin')]
@app.post('/api/datasets')
def create_dataset(body:dict,u=Depends(user)):
    d=store('dataset',dict(id=uid(),owner=u,name=str(body.get('name','Untitled dataset'))[:160],versions=[],latest=None,contract=[],notes={},shared=[],created=now()));audit(u,'dataset.create',d['id']);return d
@app.get('/api/datasets/{id}')
def dataset(id:str,u=Depends(user)):
    d=owned('dataset',id,u);return dict(**public(d),snapshots=[public(get('version',x)) for x in reversed(d['versions'])])
@app.post('/api/datasets/{id}/upload')
def upload(id:str,file:UploadFile=File(...),name:str=Form(''),u=Depends(user)):
    d=owned('dataset',id,u,True)
    if d.get('source_id'):raise ValueError('Remote dataset cannot accept Excel uploads')
    if not (file.filename or '').lower().endswith('.xlsx'):raise ValueError('Only .xlsx workbooks supported')
    vid=uid();folder=ROOT/'versions'/vid;folder.mkdir(parents=True);p=folder/'original.xlsx'
    try:
        with p.open('wb') as f:
            size=0
            while chunk:=file.file.read(1024*1024):
                size+=len(chunk)
                if size>MAX_BYTES:raise ValueError('Upload exceeds size limit')
                f.write(chunk)
        v=ingest(p,vid,d['contract']);v.update(id=vid,dataset_id=id,owner=u,name=name.strip() or (file.filename or 'Workbook'),created=now(),sha256=file_hash(p))
        prev=ver(d) if d['latest'] else None
        report=compare(d['contract'] or v['tables'],v['tables'],prev['tables'] if prev else None)
        if not report['errors']:
            for dash in all_objects('dashboard'):
                if dash['dataset_id']==id:
                    try:check_widgets(v,dash['widgets'])
                    except Exception as e:report['errors'].append(f'Dashboard {dash["title"]}: query or relationship validation failed')
        v.update(status='REJECTED' if report['errors'] else 'PUBLISHED',validation=report,relationships=[])
        if not report['errors']:
            v['relationships']=candidate_relations(v)
            if not d['contract']:d['contract']=v['tables']
            d['latest']=vid
        d['versions'].append(vid);store('version',v);store('dataset',d);audit(u,'dataset.upload',id,{'version':vid,'status':v['status']});return public(v)
    except Exception:
        shutil.rmtree(folder,ignore_errors=True);raise
@app.patch('/api/datasets/{id}/versions/{vid}')
def rename(id:str,vid:str,body:dict,u=Depends(user)):
    d=owned('dataset',id,u,True)
    if vid not in d['versions']:raise ValueError('Unknown version')
    v=get('version',vid);v['name']=str(body['name']).strip()[:160]
    if not v['name']:raise ValueError('Name required')
    store('version',v);audit(u,'version.rename',vid);return public(v)
@app.get('/api/datasets/{id}/metadata')
def metadata(id:str,version:str=None,u=Depends(user)):
    d=owned('dataset',id,u);v=ver(d,version);return public(v)
@app.post('/api/datasets/{id}/notes')
def note(id:str,body:dict,u=Depends(user)):
    d=owned('dataset',id,u,True);v=ver(d);t=table(v,body['table']);c=column(v,t['name'],body['column']);key=t['name']+'\u001f'+c['name'];n=d['notes'].setdefault(key,{'approved':'','draft':'','history':[]});action=body['action']
    if action=='generate':n['draft']=notes(t,c)
    elif action=='accept':
        text=str(body.get('text',n['draft'])).strip()
        if not text or len(text)>4000:raise ValueError('Notes must contain 1–4000 characters')
        n['approved']=text;n['history'].append(dict(text=text,user=u,time=now(),revision=len(n['history'])+1));n['draft']=''
    else:raise ValueError('Unknown action')
    store('dataset',d);audit(u,'metadata.'+action,id,{'table':t['name'],'column':c['name']});return n
@app.post('/api/datasets/{id}/relationships')
def validate_relation(id:str,body:dict,u=Depends(user)):
    d=owned('dataset',id,u);return relation(ver(d,body.get('version')),body['join'])

@app.get('/api/plans')
def plans(u=Depends(user)):return [p for p in all_objects('plan') if p['owner']==u]
@app.post('/api/plans')
def plan(body:dict,u=Depends(user)):
    d=owned('dataset',body['dataset_id'],u);v=ver(d,body.get('version_id'));prompt=str(body['prompt']).strip()
    if not prompt or len(prompt)>12000:raise ValueError('Prompt must contain 1–12,000 characters')
    old=owned('plan',body['plan_id'],u,True) if body.get('plan_id') else None
    target=owned('dashboard',body['dashboard_id'],u,True) if body.get('dashboard_id') else None
    if target and target['dataset_id']!=d['id']:raise ValueError('Dashboard dataset mismatch')
    if target and not old:old=dict(title=target['title'],widgets=target['widgets'],dataset_id=d['id'],revision=0,id=None,target_dashboard_id=target['id'],target_revision=target['revision'])
    if old and old['dataset_id']!=d['id']:raise ValueError('Plan dataset mismatch')
    proposal=make_plan(prompt,v,old)
    if not isinstance(proposal,dict) or not isinstance(proposal.get('widgets'),list):raise ValueError('Invalid AI plan')
    joins_allowed=bool(re.search(r'\b(join|link|merge|combine|relate)\b',prompt,re.I)) and not re.search(r'\b(no|without|do not|don.t)\s+(automatically\s+)?join\b',prompt,re.I)
    prior_joins=[w.get('join') for w in (old or {}).get('widgets',[]) if w.get('join')]
    for w in proposal['widgets']:
        if w.get('join') and not joins_allowed and w['join'] not in prior_joins:raise ValueError('New joins require explicit user intent')
    p=dict(id=uid(),owner=u,dataset_id=d['id'],version_id=v['id'],metadata_digest=hashlib.sha256(dump(d['notes']).encode()).hexdigest(),target_dashboard_id=(old or {}).get('target_dashboard_id'),target_revision=(old or {}).get('target_revision'),revision=(old['revision']+1 if old else 1),previous_id=old['id'] if old else None,title=str(proposal.get('title','Dashboard'))[:160],summary=str(proposal.get('summary','')),widgets=proposal['widgets'],questions=proposal.get('questions',[]),prompt=prompt,status='AWAITING_APPROVAL',created=now(),ai_mode=mode(),evidence=[],errors=[])
    try:p['evidence']=check_widgets(v,p['widgets'])
    except (ValueError,KeyError) as e:p['errors']=[str(e)]
    except Exception:p['errors']=['Query execution failed. Check data engine configuration.']
    if p['questions'] or p['errors']:p['status']='REVIEW_REQUIRED'
    if old and old.get('id') and old['status']!='BUILT':
        old['status']='SUPERSEDED';store('plan',old)
    store('plan',p);audit(u,'plan.create',p['id']);return p
@app.patch('/api/plans/{id}')
def edit_plan(id:str,body:dict,u=Depends(user)):
    p=owned('plan',id,u,True)
    if p['status'] not in ('AWAITING_APPROVAL','REVIEW_REQUIRED'):raise ValueError('Plan is immutable')
    d=owned('dataset',p['dataset_id'],u);v=ver(d,p['version_id']);ws=body['widgets']; prior=[w.get('join') for w in p['widgets']]
    if any(w.get('join') and w['join'] not in prior for w in ws):raise ValueError('New join requires a revised chat plan')
    p=dict(p,id=uid(),previous_id=id,revision=p['revision']+1,metadata_digest=hashlib.sha256(dump(d['notes']).encode()).hexdigest(),widgets=ws,evidence=check_widgets(v,ws),status='REVIEW_REQUIRED' if p['questions'] else 'AWAITING_APPROVAL',errors=[]);old=get('plan',id);old['status']='SUPERSEDED';store('plan',old);store('plan',p);return p
@app.post('/api/plans/{id}/build')
def build(id:str,body:dict,u=Depends(user)):
    p=owned('plan',id,u,True)
    if p['status']!='AWAITING_APPROVAL' or body.get('revision')!=p['revision'] or body.get('approve') is not True:raise ValueError('Explicit approval of the current valid revision required')
    d=owned('dataset',p['dataset_id'],u);v=ver(d,p['version_id']);
    if p['metadata_digest']!=hashlib.sha256(dump(d['notes']).encode()).hexdigest():raise ValueError('Metadata changed; revise the plan before building')
    check_widgets(v,p['widgets']);
    if d['latest']!=v['id']:check_widgets(ver(d),p['widgets'])
    fingerprint=hashlib.sha256(dump(p).encode()).hexdigest()
    if p.get('target_dashboard_id'):
        dash=owned('dashboard',p['target_dashboard_id'],u,True)
        if dash['revision']!=p['target_revision']:raise ValueError('Dashboard changed since planning; revise the plan')
        dash['history'].append(dict(revision=dash['revision'],title=dash['title'],widgets=dash['widgets'],time=now()))
        dash.update(title=p['title'],widgets=p['widgets'],revision=dash['revision']+1,plan_id=id,plan_hash=fingerprint,approved_at=now(),approved_by=u)
        store('dashboard',dash)
    else:
        dash=store('dashboard',dict(id=uid(),owner=u,dataset_id=d['id'],title=p['title'],widgets=p['widgets'],plan_id=id,plan_hash=fingerprint,approved_at=now(),approved_by=u,shared=[],revision=1,history=[],version_policy='LATEST_VALID',created=now()))
    p['status']='BUILT';p['dashboard_id']=dash['id'];store('plan',p);audit(u,'dashboard.build',dash['id'],{'plan':id,'hash':fingerprint});return dash
@app.get('/api/dashboards')
def dashboards(u=Depends(user)):return [d for d in all_objects('dashboard') if d['owner']==u or u in d.get('shared',[]) or (os.environ.get('ATLAS_DEMO_MODE','false').lower()=='true' and u=='viewer' and d['owner']=='admin')]
@app.get('/api/dashboards/{id}/conversation')
def conversation(id:str,u=Depends(user)):
    dash=owned('dashboard',id,u);out=[];pid=dash['plan_id']
    if dash['owner']!=u:return []
    while pid:
        p=get('plan',pid);out.append(dict(prompt=p['prompt'],summary=p['summary'],revision=p['revision']));pid=p.get('previous_id')
    return list(reversed(out))
@app.get('/api/dashboards/{id}')
def dashboard(id:str,u=Depends(user)):return owned('dashboard',id,u)
@app.patch('/api/dashboards/{id}')
def edit_dash(id:str,body:dict,u=Depends(user)):
    d=owned('dashboard',id,u,True);ds=owned('dataset',d['dataset_id'],u);v=ver(ds);ws=body.get('widgets',d['widgets']);check_widgets(v,ws)
    if any(w.get('join') and w['join'] not in [x.get('join') for x in d['widgets']] for w in ws):raise ValueError('New join requires a planning workflow')
    if body.get('revision')!=d['revision']:raise ValueError('Dashboard revision conflict')
    d['history'].append(dict(revision=d['revision'],widgets=d['widgets'],title=d['title'],time=now()));d.update(widgets=ws,title=str(body.get('title',d['title']))[:160],revision=d['revision']+1);store('dashboard',d);audit(u,'dashboard.edit',id);return d
@app.post('/api/dashboards/{id}/share')
def share(id:str,body:dict,u=Depends(user)):
    d=owned('dashboard',id,u,True);ds=owned('dataset',d['dataset_id'],u,True);target=str(body['user']);users=[x.split(':',1)[0] for x in os.environ.get('ATLAS_USERS','admin:atlas-demo,viewer:viewer-demo').split(',')]
    if target not in users:raise ValueError('Unknown user')
    if body.get('grant_dataset') is not True:raise ValueError('Explicit dataset access grant required')
    if ds.get('source_id'):raise ValueError('Remote sharing requires enterprise per-user authorization, not available in local mode')
    d['shared']=sorted(set(d['shared']+[target]));ds['shared']=sorted(set(ds['shared']+[target]));store('dashboard',d);store('dataset',ds);audit(u,'dashboard.share',id,{'viewer':target});return d
@app.post('/api/dashboards/{id}/query')
def query(id:str,body:dict,u=Depends(user)):
    d=owned('dashboard',id,u);ds=owned('dataset',d['dataset_id'],u);v=ver(ds,body.get('version_id'));w=next((w for w in d['widgets'] if w['id']==body['widget_id'] and w.get('visible',True)),None)
    if not w:raise ValueError('Unknown or hidden widget')
    result=execute(v,w,body.get('filters'));audit(u,'widget.query',id,{'widget':w['id'],'version':v['id']});return dict(**result,version_id=v['id'])
@app.get('/api/sources')
def sources(u=Depends(user)):return [public(s) for s in all_objects('source') if s['owner']==u]
@app.post('/api/sources')
def source(body:dict,u=Depends(user)):
    if u!='admin':raise HTTPException(403,'Administrator required')
    typ=body['type'];cfg=body['config']
    if typ not in ('trino','starburst','databricks'):raise ValueError('Unsupported connector')
    if not all(cfg.get(k) for k in ['host','catalog','schema']+(['http_path'] if typ=='databricks' else ['user'])):raise ValueError('Connection fields required')
    if not re.fullmatch(r'[A-Za-z0-9.-]+',cfg['host']):raise ValueError('Invalid host')
    allow=os.environ.get('ATLAS_ALLOWED_REMOTE_HOSTS','').split(',')
    if cfg['host'] not in allow:raise ValueError('Host must be in ATLAS_ALLOWED_REMOTE_HOSTS')
    if cfg.get('secret_env') and not re.fullmatch(r'ATLAS_SOURCE_[A-Z0-9_]+',cfg['secret_env']):raise ValueError('Secret reference must begin ATLAS_SOURCE_')
    s=store('source',dict(id=uid(),owner=u,name=str(body['name']),type=typ,config=cfg));return public(s)
@app.post('/api/sources/{id}/sync')
def sync(id:str,u=Depends(user)):
    s=owned('source',id,u,True);tables=connectors.sync(s)
    if not tables:raise ValueError('No visible tables')
    ds=next((x for x in all_objects('dataset') if x.get('source_id')==id),None) or dict(id=uid(),owner=u,name=s['name'],versions=[],contract=[],notes={},shared=[],source_id=id)
    v=dict(id=uid(),owner=u,dataset_id=ds['id'],name='Metadata sync '+now(),created=now(),tables=tables,rows=None,source_id=id,dialect=s['type'],relationships=[],status='PUBLISHED',validation={'errors':[],'warnings':['Live data is not a frozen snapshot.']});ds['versions'].append(v['id']);ds['latest']=v['id'];ds['contract']=tables;store('version',v);store('dataset',ds);audit(u,'source.sync',id);return public(ds)
@app.post('/api/sources/{id}/test')
def test_connection(id:str,u=Depends(user)):
    s=owned('source',id,u,True);return {'ok':connectors.remote_query(s,'SELECT 1')!=[]}
@app.get('/api/graph')
def graph(u=Depends(user)):
    nodes=[];edges=[]
    for d in datasets(u):
        if not d.get('latest'):continue
        v=ver(d);did=d['id'];nodes.append(dict(id=did,label=d['name'],type='Dataset'))
        for t in v['tables']:
            tid=did+':'+t['name'];nodes.append(dict(id=tid,label=t['name'],type='Table',dataset_id=did,table=t['name']));edges.append(dict(source=did,target=tid,type='CONTAINS'))
            for c in t['columns']:
                cid=tid+':'+c['name'];nodes.append(dict(id=cid,label=c['name'],type='Column',dataset_id=did,table=t['name'],column=c['name']));edges.append(dict(source=tid,target=cid,type='CONTAINS'))
        for j in v.get('relationships',[]):edges.append(dict(source=did+':'+j['left_table'],target=did+':'+j['right_table'],type='CANDIDATE',evidence=j['evidence']))
        for dash in dashboards(u):
            if dash['dataset_id']!=did:continue
            nodes.append(dict(id=dash['id'],label=dash['title'],type='Dashboard'))
            for w in dash['widgets']:
                edges.append(dict(source=did+':'+w['table'],target=dash['id'],type='USED_BY'))
                for f in (w.get('field'),w.get('dimension'),w.get('order_field')):
                    if f and f!='*':
                        t,c=f.split('.',1) if '.' in f else (w['table'],f)
                        edges.append(dict(source=did+':'+t+':'+c,target=dash['id'],type='USED_BY'))
                if w.get('join'):
                    j=w['join'];edges.append(dict(source=did+':'+j['left_table'],target=did+':'+j['right_table'],type='USED_JOIN'))
    return dict(nodes=nodes,edges=edges)
@app.get('/api/audit')
def audits(u=Depends(user)):return [a for a in all_objects('audit') if a['owner']==u][-200:][::-1]

WEB=Path(__file__).resolve().parent.parent/'web'
@app.get('/')
def home():return FileResponse(WEB/'index.html')
app.mount('/assets',StaticFiles(directory=WEB),name='assets')
