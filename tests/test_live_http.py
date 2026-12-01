"""Full HTTP boundary test with a running server, not a mocked backend."""
import os,subprocess,sys,tempfile,time,pathlib,socket
import httpx
ROOT=pathlib.Path(__file__).resolve().parents[1]
def test_live_http():
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    env={**os.environ,'ATLAS_ENGINE':os.environ.get('ATLAS_HTTP_ENGINE','sqlite'),'ATLAS_AI_MODE':'mock','ATLAS_DATA':tempfile.mkdtemp(prefix='atlas-http-'),'ATLAS_USERS':'admin:atlas-demo,viewer:viewer-demo'}
    proc=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port',str(port)],cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        with httpx.Client(base_url=f'http://127.0.0.1:{port}',auth=('admin','atlas-demo'),trust_env=False,timeout=10) as c:
            for i in range(80):
                try:
                    if c.get('/').status_code==200:break
                except httpx.ConnectError:time.sleep(.1)
            else:raise AssertionError('HTTP service failed to start')
            assert 'Atlas Studio' in c.get('/').text;assert c.get('/assets/app.js').status_code==200
            def post(path,data):
                r=c.post('/api'+path,json=data);assert r.status_code==200,r.text;return r.json()
            d=post('/datasets',{'name':'HTTP workbook'})['id']
            with (ROOT/'samples/sales_day1.xlsx').open('rb') as f:
                r=c.post(f'/api/datasets/{d}/upload',files={'file':('sales_day1.xlsx',f)});assert r.status_code==200,r.text;assert r.json()['rows']==9
            p=post('/plans',{'dataset_id':d,'prompt':'Build Sales dashboard showing amount by region.'});assert p['status']=='AWAITING_APPROVAL';dash=post(f'/plans/{p["id"]}/build',{'approve':True,'revision':p['revision']});w=next(w for w in dash['widgets'] if w['agg']=='SUM' and w['kind']=='KPI');assert post(f'/dashboards/{dash["id"]}/query',{'widget_id':w['id']})['rows']==[[650]]
            assert c.get('/api/graph').status_code==200;assert c.get('/api/audit').status_code==200
    finally:proc.terminate();proc.wait(timeout=10)
