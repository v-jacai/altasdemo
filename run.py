"""Local single-worker launcher. No credentials are written by this script."""
from pathlib import Path
import os, argparse

def load_env():
    p=Path(__file__).resolve().parent/'.env'
    if p.exists():
        for line in p.read_text().splitlines():
            line=line.strip()
            if not line or line.startswith('#') or '=' not in line:continue
            key,value=line.split('=',1);os.environ.setdefault(key.strip(),value.strip().strip('"').strip("'"))

def main():
    load_env();os.environ.setdefault('ATLAS_DEMO_MODE','true');parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=8000);parser.add_argument('--engine',choices=['duckdb','sqlite']);args=parser.parse_args()
    if args.engine:os.environ['ATLAS_ENGINE']=args.engine
    if os.environ.get('ATLAS_ENGINE','duckdb')=='duckdb':
        try:import duckdb
        except ImportError:raise SystemExit('DuckDB is missing. Install requirements.txt. SQLite is available only as an explicit test mode.')
    import uvicorn
    uvicorn.run('app.main:app',host='127.0.0.1',port=args.port,workers=1)
if __name__=='__main__':main()
