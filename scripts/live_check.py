"""Opt-in live AI + DuckDB check using synthetic Excel records and a temporary catalog."""
import os,sys,tempfile,pathlib,hashlib
ROOT=pathlib.Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from run import load_env
load_env()
if not os.environ.get('DEEPSEEK_API_KEY'):raise SystemExit('Set DEEPSEEK_API_KEY in .env or environment.')
if os.environ.get('ATLAS_ALLOW_REMOTE_AI','false').lower()!='true':raise SystemExit('Set ATLAS_ALLOW_REMOTE_AI=true to explicitly allow synthetic metadata to be sent to DeepSeek.')
import httpx
try:
    r=httpx.get(os.environ.get('DEEPSEEK_BASE_URL','https://api.deepseek.com').rstrip('/')+'/models',headers={'Authorization':'Bearer '+os.environ['DEEPSEEK_API_KEY']},timeout=30)
    print('Model discovery HTTP status:',r.status_code)
    if r.status_code!=200:raise SystemExit('Model discovery failed; check credentials and connectivity.')
    names=[m['id'] for m in r.json()['data']];print('Available model IDs:',', '.join(names))
    chosen=os.environ.get('DEEPSEEK_MODEL','deepseek-chat')
    if chosen not in names:raise SystemExit('Configured model is not listed. Set DEEPSEEK_MODEL to an available compatible model.')
except httpx.HTTPError as e:raise SystemExit('Live provider connection failed: '+type(e).__name__)
import duckdb
from fastapi.testclient import TestClient
with tempfile.TemporaryDirectory(prefix='atlas-live-') as tmp:
    os.environ.update(ATLAS_ENGINE='duckdb',ATLAS_AI_MODE='deepseek',ATLAS_DATA=tmp,ATLAS_USERS='live:synthetic-test-only')
    from app.main import app
    c=TestClient(app);auth=('live','synthetic-test-only')
    def call(method,path,**kw):
        r=c.request(method,'/api'+path,auth=auth,**kw);assert r.status_code==200,(r.status_code,r.json());return r.json()
    ds=call('POST','/datasets',json={'name':'Synthetic sales'})['id']
    def upload(name):
        with (ROOT/'samples'/name).open('rb') as f:return call('POST',f'/datasets/{ds}/upload',files={'file':(name,f)})
    v=upload('sales_day1.xlsx');assert v['engine']=='duckdb' and v['rows']==9
    def plan(prompt):
        p=call('POST','/plans',json={'dataset_id':ds,'prompt':prompt});assert p['status']=='AWAITING_APPROVAL',(p['questions'],p['errors']);return p
    p=plan('Use only the Sales sheet. The amount column is a GBP sale amount. Create exactly one KPI named Total Sales which sums amount. Do not join any tables.');assert len(p['widgets'])==1 and not p['widgets'][0].get('join')
    d=call('POST',f'/plans/{p["id"]}/build',json={'approve':True,'revision':p['revision']});w=d['widgets'][0]
    def query(d,w,version=None):return call('POST',f'/dashboards/{d}/query',json={'widget_id':w,'version_id':version})['rows']
    assert query(d['id'],w['id'])==[[650]]
    j=plan('Join Sales.customer_id = Customers.customer_id using a LEFT JOIN, then create exactly one bar chart summing Sales.amount (GBP) by Customers.country. Keep unmatched sales in a null group.');assert len(j['widgets'])==1 and j['widgets'][0].get('join')
    dj=call('POST',f'/plans/{j["id"]}/build',json={'approve':True,'revision':j['revision']});assert sum(x[1] for x in query(dj['id'],dj['widgets'][0]['id']))==650
    v2=upload('sales_day2.xlsx');assert v2['status']=='PUBLISHED';assert query(d['id'],w['id'])==[[1300]];assert query(d['id'],w['id'],v['id'])==[[650]]
    assert upload('sales_bad_schema.xlsx')['status']=='REJECTED';assert upload('sales_duplicate_key.xlsx')['status']=='REJECTED'
    n=call('POST',f'/datasets/{ds}/notes',json={'table':'Sales','column':'amount','action':'generate'});assert n['draft'];print('PASS: Live DeepSeek planning, real DuckDB import and queries, approval, joins, version switching, schema and cardinality rejection, AI notes.')
