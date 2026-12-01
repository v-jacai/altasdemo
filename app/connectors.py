import os,re
from contextlib import contextmanager
from .core import ident

@contextmanager
def connection(s):
    cfg=s['config']; token=os.environ.get(cfg.get('secret_env',''),'')
    if s['type'] in ('trino','starburst'):
        import trino
        from trino.auth import BasicAuthentication
        c=trino.dbapi.connect(host=cfg['host'],port=int(cfg.get('port',443)),user=cfg['user'],http_scheme='https',catalog=cfg['catalog'],schema=cfg['schema'],auth=BasicAuthentication(cfg['user'],token) if token else None,request_timeout=30)
    elif s['type']=='databricks':
        from databricks import sql
        if not token:raise ValueError('Secret environment variable is missing')
        c=sql.connect(server_hostname=cfg['host'],http_path=cfg['http_path'],access_token=token)
    else:raise ValueError('Unsupported connector')
    try:yield c
    finally:c.close()

def remote_query(s,sql,args=()):
    with connection(s) as c:
        cur=c.cursor()
        try:cur.execute(sql,list(args));return cur.fetchmany(501)
        finally:cur.close()

def sync(s):
    cfg=s['config'];cat=cfg['catalog'];schema=cfg['schema'];q=lambda x:'`'+x.replace('`','``')+'`' if s['type']=='databricks' else ident(x)
    with connection(s) as c:
        cur=c.cursor()
        try:
            cur.execute(f'SELECT table_name,column_name,data_type FROM {q(cat)}.information_schema.columns WHERE table_schema = ? ORDER BY table_name,ordinal_position',[schema]); rows=cur.fetchmany(20001)
            if len(rows)>20000:raise ValueError('Scope exceeds 20,000 columns; narrow the schema')
            tables={}
            for t,n,typ in rows:
                tables.setdefault(t,dict(name=t,physical=[cat,schema,t],rows=None,columns=[]))['columns'].append(dict(name=n,type=typ,comment='',notes=''))
            # Comments are fetched separately because dialects differ.
            for t in tables.values():
                try:
                    cur.execute(('DESCRIBE TABLE ' if s['type']=='databricks' else 'SHOW COLUMNS FROM ')+'.'.join(q(x) for x in t['physical']))
                    comments={r[0]:str(r[2 if s['type']=='databricks' else 3] or '') for r in cur.fetchall() if len(r)>(2 if s['type']=='databricks' else 3)}
                    for col in t['columns']:col['comment']=comments.get(col['name'],'')
                except Exception:pass
            return list(tables.values())
        finally:cur.close()
