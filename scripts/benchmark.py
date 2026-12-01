"""Opt-in synthetic import/query benchmark; never uses customer data."""
import sys, pathlib, os, argparse, tempfile, time, json
ROOT=pathlib.Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from openpyxl import Workbook

def main():
    p=argparse.ArgumentParser();p.add_argument('--rows',type=int,default=100000);p.add_argument('--engine',choices=['duckdb','sqlite'],default='duckdb');args=p.parse_args()
    if not 1<=args.rows<=10000000:raise SystemExit('Choose 1 to 10 million rows')
    with tempfile.TemporaryDirectory(prefix='atlas-bench-') as d:
        os.environ.update(ATLAS_ENGINE=args.engine,ATLAS_DATA=d)
        from app.core import ingest,uid
        from app.query import execute
        f=pathlib.Path(d)/'benchmark.xlsx';w=Workbook(write_only=True);t=time.perf_counter()
        for offset in range(0,args.rows,1_000_000):
            sh=w.create_sheet('Sales_'+str(offset//1000000+1));sh.append(['id','amount','region'])
            for i in range(offset,min(offset+1_000_000,args.rows)):sh.append([f'S{i}',i%1000,'Region '+str(i%10)])
        w.save(f);gen=time.perf_counter()-t;t=time.perf_counter();v=ingest(f,uid());ing=time.perf_counter()-t;t=time.perf_counter();total=sum(execute(v,{'table':s['name'],'kind':'KPI','agg':'SUM','field':'amount'})['rows'][0][0] for s in v['tables']);query=time.perf_counter()-t
        assert v['rows']==args.rows and total==sum(i%1000 for i in range(args.rows))
        print(json.dumps({'engine':args.engine,'rows':v['rows'],'workbook_generation_seconds':gen,'import_and_profile_seconds':ing,'query_seconds':query,'total':total,'workbook_bytes':f.stat().st_size},indent=2))
if __name__=='__main__':main()
