import os,tempfile, pathlib, sys
os.environ.setdefault('ATLAS_ENGINE','sqlite');os.environ.setdefault('ATLAS_AI_MODE','mock');os.environ.setdefault('ATLAS_DATA',tempfile.mkdtemp(prefix='atlas-test-'))
from fastapi.testclient import TestClient
from app.main import app
from app.core import ENGINE
from app.query import execute
from app.ai import make_plan
import pytest
A=('admin','atlas-demo'); V=('viewer','viewer-demo'); C=TestClient(app); S=pathlib.Path(__file__).resolve().parents[1]/'samples'
def req(m,p,auth=A,**kw):return C.request(m,'/api'+p,auth=auth,**kw)
def ok(m,p,**kw):
 r=req(m,p,**kw);assert r.status_code==200,r.text;return r.json()
def ds():return ok('POST','/datasets',json={'name':'Sales workbook'})
def upload(d,name):
 with (S/name).open('rb') as f:return ok('POST',f'/datasets/{d}/upload',files={'file':(name,f)},data={'name':name})
def plan(d,p):return ok('POST','/plans',json={'dataset_id':d,'prompt':p})
def build(p):return ok('POST',f'/plans/{p["id"]}/build',json={'approve':True,'revision':p['revision']})
def query(d,w,v=None,auth=A):return ok('POST',f'/dashboards/{d}/query',auth=auth,json={'widget_id':w,'version_id':v})
def test_end_to_end():
 d=ds()['id'];v=upload(d,'sales_day1.xlsx');assert v['rows']==9 and len(v['tables'])==3
 p=plan(d,'Build a dashboard using Sales. Show amount by region.');assert p['status']=='AWAITING_APPROVAL' and all(not w.get('join') for w in p['widgets']);assert req('GET','/dashboards').json()==[]
 assert req('POST',f'/plans/{p["id"]}/build',json={'approve':False,'revision':1}).status_code==400
 dash=build(p);did=dash['id'];amount=next(w for w in dash['widgets'] if w['agg']=='SUM' and w['kind']=='KPI');assert query(did,amount['id'])['rows']==[[650]]
 w=dict(id='distinct',title='Customers',table='Sales',kind='KPI',field='customer_id',agg='COUNT_DISTINCT');ws=dash['widgets']+[w];dash=ok('PATCH',f'/dashboards/{did}',json={'revision':dash['revision'],'widgets':ws});assert query(did,'distinct')['rows']==[[3]]
 w=dict(id='first',title='First',table='Sales',kind='KPI',field='amount',agg='FIRST',order_field='sale_id');dash=ok('PATCH',f'/dashboards/{did}',json={'revision':dash['revision'],'widgets':dash['widgets']+[w]});assert query(did,'first')['rows']==[[100]]
 v2=upload(d,'sales_day2.xlsx');assert query(did,amount['id'])['rows']==[[1300]];assert query(did,amount['id'],v['id'])['rows']==[[650]]
 assert upload(d,'sales_bad_schema.xlsx')['status']=='REJECTED';assert query(did,amount['id'])['rows']==[[1300]]
 assert ok('PATCH',f'/datasets/{d}/versions/{v2["id"]}',json={'name':'Day 2'})['name']=='Day 2'
 assert req('GET',f'/dashboards/{did}',auth=V).status_code==403
 ok('POST',f'/dashboards/{did}/share',json={'user':'viewer','grant_dataset':True});assert query(did,amount['id'],auth=V)['rows']==[[1300]]
 assert req('PATCH',f'/dashboards/{did}',auth=V,json={'revision':1,'widgets':[]}).status_code==403
 n=ok('POST',f'/datasets/{d}/notes',json={'table':'Sales','column':'amount','action':'generate'});assert n['draft'];n=ok('POST',f'/datasets/{d}/notes',json={'table':'Sales','column':'amount','action':'accept','text':'Sale amount in GBP'});assert n['history'][0]['revision']==1
 assert next(c for t in ok('GET',f'/datasets/{d}/metadata')['tables'] if t['name']=='Sales' for c in t['columns'] if c['name']=='amount')['notes']=='Sale amount in GBP'
 g=ok('GET','/graph');assert any(e['type']=='USED_BY' for e in g['edges']);assert any(n['type']=='Column' for n in g['nodes']);assert ok('GET','/audit')

def test_joins_and_version_gate():
 d=ds()['id'];upload(d,'sales_day1.xlsx');p=plan(d,'Join Sales.customer_id = Customers.customer_id and show amount by country.');assert p['status']=='AWAITING_APPROVAL',p;w=next(w for w in p['widgets'] if w.get('join'));dash=build(p);assert sum(r[1] for r in query(dash['id'],w['id'])['rows'])==650
 assert upload(d,'sales_duplicate_key.xlsx')['status']=='REJECTED';assert sum(r[1] for r in query(dash['id'],w['id'])['rows'])==650

def test_independent_tables_and_revision():
 d=ds()['id'];upload(d,'sales_day1.xlsx');p=plan(d,'Build Sales and Inventory reports.');assert {'Sales','Inventory'}=={w['table'] for w in p['widgets']};assert not any(w.get('join') for w in p['widgets']);p2=ok('PATCH',f'/plans/{p["id"]}',json={'widgets':p['widgets'][:-1]});assert p2['revision']==2 and p2['previous_id']==p['id'];assert req('POST',f'/plans/{p2["id"]}/build',json={'approve':True,'revision':1}).status_code==400

def test_access_and_validation():
 assert C.get('/api/datasets').status_code==401
 d=ds()['id'];v=upload(d,'sales_day1.xlsx');p=plan(d,'Build Sales dashboard');dash=build(p);w=dict(id='bad',title='Unsafe',table='Sales',kind='KPI',field='region',agg='SUM');assert req('PATCH',f'/dashboards/{dash["id"]}',json={'revision':1,'widgets':[w]}).status_code==400
 assert req('POST',f'/dashboards/{dash["id"]}/query',json={'widget_id':dash['widgets'][0]['id'],'version_id':'bad'}).status_code==400
 assert req('GET',f'/datasets/{d}',auth=V).status_code==403
 assert req('POST','/sources',json={'type':'trino','name':'Bad','config':{'host':'localhost','catalog':'x','schema':'x','user':'x'}}).status_code==400

def test_all_aggregations_and_filter():
 d=ds()['id'];upload(d,'sales_day1.xlsx');p=plan(d,'Build Sales dashboard');dash=build(p);v=ok('GET',f'/datasets/{d}/metadata');expected={'SUM':650,'AVG':162.5,'MIN':50,'MAX':300,'COUNT':4,'COUNT_DISTINCT':4,'FIRST':100,'LAST':50};ws=[]
 for agg,value in expected.items():
  w=dict(id=agg,title=agg,table='Sales',kind='KPI',field='amount',agg=agg,order_field='sale_id');ws.append(w)
 ws.append(dict(id='filtered',title='East',table='Sales',kind='KPI',field='amount',agg='SUM',filters=[{'field':'region','op':'eq','value':'East'}]))
 dash=ok('PATCH',f'/dashboards/{dash["id"]}',json={'revision':dash['revision'],'widgets':ws});
 for agg,value in expected.items():assert query(dash['id'],agg)['rows']==[[value]]
 assert query(dash['id'],'filtered')['rows']==[[400]]
 ws[0]['visible']=False;dash=ok('PATCH',f'/dashboards/{dash["id"]}',json={'revision':dash['revision'],'widgets':ws});assert req('POST',f'/dashboards/{dash["id"]}/query',json={'widget_id':'SUM'}).status_code==400

def test_plan_revision_and_approval_guards():
 d=ds()['id'];upload(d,'sales_day1.xlsx');p=plan(d,'Build Sales dashboard');p2=ok('PATCH',f'/plans/{p["id"]}',json={'widgets':p['widgets'][:-1]});assert req('POST',f'/plans/{p["id"]}/build',json={'approve':True,'revision':p['revision']}).status_code==400
 dash=build(p2);assert req('POST',f'/plans/{p2["id"]}/build',json={'approve':True,'revision':p2['revision']}).status_code==400
 # Approved chat edit updates the original dashboard, not a duplicate.
 p3=ok('POST','/plans',json={'dataset_id':d,'dashboard_id':dash['id'],'prompt':'Add Inventory quantity'});assert p3['status']=='AWAITING_APPROVAL';new=build(p3);assert new['id']==dash['id'] and new['revision']==2;assert len(new['history'])==1
 p4=plan(d,'Build Sales dashboard');ok('POST',f'/datasets/{d}/notes',json={'table':'Sales','column':'amount','action':'accept','text':'GBP amount'});assert req('POST',f'/plans/{p4["id"]}/build',json={'approve':True,'revision':p4['revision']}).status_code==400

def test_provider_contract(monkeypatch):
 from app import ai
 d=ds()['id'];upload(d,'sales_day1.xlsx');monkeypatch.setenv('ATLAS_AI_MODE','deepseek');monkeypatch.setenv('ATLAS_ALLOW_REMOTE_AI','true');monkeypatch.setenv('DEEPSEEK_API_KEY','synthetic-not-real');seen=[]
 class FakeClient:
  def __init__(self,**kw):pass
  def __enter__(self):return self
  def __exit__(self,*a):pass
  def post(self,url,headers,json):
   import httpx, json as j
   seen.append((url,headers,json));proposal={'title':'Synthetic provider','summary':'Mock HTTP response','widgets':[{'title':'Sales','kind':'KPI','table':'Sales','agg':'SUM','field':'amount','dimension':None}],'questions':[]};return httpx.Response(200,json={'choices':[{'message':{'content':j.dumps(proposal)}}]})
 monkeypatch.setattr(ai.httpx,'Client',FakeClient)
 p=plan(d,'Use Sales amount');assert p['status']=='AWAITING_APPROVAL' and p['ai_mode']=='deepseek';dash=build(p);assert query(dash['id'],dash['widgets'][0]['id'])['rows']==[[650]];assert seen and seen[0][1]['Authorization']=='Bearer synthetic-not-real';assert 'tables' in seen[0][2]['messages'][1]['content']
 monkeypatch.setenv('ATLAS_ALLOW_REMOTE_AI','false');assert req('POST','/plans',json={'dataset_id':d,'prompt':'Sales'}).status_code==400

def test_single_sheet_workbook():
 import io
 from openpyxl import Workbook
 book=Workbook();sheet=book.active;sheet.title='Only';sheet.append(['id','amount']);sheet.append(['A',10]);sheet.append(['B',25]);buf=io.BytesIO();book.save(buf);buf.seek(0)
 d=ds()['id'];v=ok('POST',f'/datasets/{d}/upload',files={'file':('single.xlsx',buf)});assert len(v['tables'])==1 and v['rows']==2
 p=plan(d,'Build Only dashboard with amount');assert p['status']=='AWAITING_APPROVAL' and all(not w.get('join') for w in p['widgets']);dash=build(p);w=next(w for w in dash['widgets'] if w['agg']=='SUM');assert query(dash['id'],w['id'])['rows']==[[35]]

def test_connector_contract_and_notes_survive_sync(monkeypatch):
 from app import connectors
 monkeypatch.setenv('ATLAS_ALLOWED_REMOTE_HOSTS','analytics.example.invalid')
 fake_tables=[{'name':'RemoteSales','physical':['catalog','analytics','RemoteSales'],'rows':None,'columns':[{'name':'amount','type':'BIGINT','comment':'Original comment','notes':''}]}]
 import copy
 monkeypatch.setattr(connectors,'sync',lambda s:copy.deepcopy(fake_tables));monkeypatch.setattr(connectors,'remote_query',lambda s,q,args=():[(1 if q=='SELECT 1' else 42,)])
 for typ in ('trino','starburst','databricks'):
  s=ok('POST','/sources',json={'name':typ,'type':typ,'config':{'host':'analytics.example.invalid','catalog':'catalog','schema':'analytics','user':'sample','http_path':'/sql/sample','secret_env':'ATLAS_SOURCE_SAMPLE'}})
  assert ok('POST',f'/sources/{s["id"]}/test')['ok'];d=ok('POST',f'/sources/{s["id"]}/sync')['id'];ok('POST',f'/datasets/{d}/notes',json={'table':'RemoteSales','column':'amount','action':'accept','text':'Approved amount definition'});ok('POST',f'/sources/{s["id"]}/sync');c=ok('GET',f'/datasets/{d}/metadata')['tables'][0]['columns'][0];assert c['notes']=='Approved amount definition' and c['comment']=='Original comment'
  p=plan(d,'Use RemoteSales amount');assert p['status']=='AWAITING_APPROVAL';dash=build(p);assert query(dash['id'],dash['widgets'][0]['id'])['rows']==[[42]]
  assert req('POST',f'/dashboards/{dash["id"]}/share',json={'user':'viewer','grant_dataset':True}).status_code==400
