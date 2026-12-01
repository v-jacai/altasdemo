from .core import *
AGGS={'COUNT','COUNT_DISTINCT','SUM','AVG','MIN','MAX','FIRST','LAST'}
KINDS={'KPI','BAR','LINE','DONUT','TABLE'}
NUMERIC=('INT','DOUBLE','DECIMAL','FLOAT','REAL','NUMERIC','NUMBER','LONG','SHORT')
def isnum(t):return any(x in t.upper() for x in NUMERIC)
def ref(v,base,j,field):
    if not isinstance(field,str):raise ValueError('Column required')
    t,name=field.split('.',1) if '.' in field else (base,field)
    if t!=base and (not j or t!=j['right_table']):raise ValueError('Field outside selected tables')
    col=column(v,t,name)
    return ('a.' if t==base else 'b.')+ident(name),col

def compile_query(v,w,filters=None):
    base=w['table'];table(v,base); j=w.get('join');agg=w.get('agg','COUNT');field=w.get('field','*');kind=w.get('kind','KPI'); dim=w.get('dimension'); params=[]
    if kind not in KINDS or agg not in AGGS:raise ValueError('Unsupported widget or aggregation')
    def physical(t):
        if v.get('source_id'):
            parts=table(v,t)['physical'];return '.'.join(ident(x) if v.get('dialect')!='databricks' else '`'+x.replace('`','``')+'`' for x in parts)
        return ident(t)
    frm=physical(base)+' a'
    if j:
        if j['left_table']!=base:raise ValueError('Join left table must match widget')
        ev=relation(v,j)
        if not ev['passed']:raise ValueError('Unsafe join: duplicate right keys or no matching records')
        if j.get('type','LEFT') not in ('LEFT','INNER'):raise ValueError('Unsupported join type')
        frm+=f' {j.get("type","LEFT")} JOIN {physical(j["right_table"])} b ON a.{ident(j["left_column"])}=b.{ident(j["right_column"])}'
    if field=='*':
        if agg!='COUNT':raise ValueError('Only COUNT accepts all rows')
        expr='COUNT(*)'
    else:
        f,c=ref(v,base,j,field)
        if agg in ('SUM','AVG') and not isnum(c['type']):raise ValueError('Numeric measure required')
        if agg in ('FIRST','LAST'):
            if dim:raise ValueError('FIRST/LAST supported for single-value widgets only')
            order,_=ref(v,base,j,w.get('order_field'))
            # Require unique non-null order key; no arbitrary tie breaking.
            oc=column(v,base,w['order_field'].split('.',1)[-1])
            if not oc.get('unique') or not order.startswith('a.'):raise ValueError('FIRST/LAST requires a unique non-null base-table order field')
            expr=f
        elif agg=='COUNT_DISTINCT':expr=f'COUNT(DISTINCT {f})'
        else:expr=f'{agg}({f})'
    wh=[]
    if kind=='KPI' and dim:raise ValueError('KPI must not use a grouping dimension')
    for filt in (w.get('filters') or [])+(filters or []):
        q,_=ref(v,base,j,filt['field']);op=filt.get('op','eq');val=filt.get('value')
        if not isinstance(val,(str,int,float,bool)) and val is not None:raise ValueError('Filter requires a scalar value')
        if op not in ('eq','gte','lte'):raise ValueError('Unsupported filter')
        wh.append(q+{'eq':' = ?','gte':' >= ?','lte':' <= ?'}[op]);params.append(val)
    where=' WHERE '+' AND '.join(wh) if wh else ''
    lim=max(1,min(int(w.get('limit',20)),500))
    if agg in ('FIRST','LAST'):
        sql=f'SELECT {expr} AS value FROM {frm}{where} ORDER BY {order} '+('ASC' if agg=='FIRST' else 'DESC')+' LIMIT 1'
    elif dim:
        d,_=ref(v,base,j,dim)
        if w.get('date_grain')=='MONTH':d=f"SUBSTR(CAST({d} AS VARCHAR),1,7)"
        sql=f'SELECT {d} AS label, {expr} AS value FROM {frm}{where} GROUP BY {d} ORDER BY '+('label ASC' if kind=='LINE' else 'value DESC, label ASC')+f' LIMIT {lim}'
    else:
        if kind!='KPI':raise ValueError('Chart requires a dimension')
        sql=f'SELECT {expr} AS value FROM {frm}{where}'
    if v.get('dialect')=='databricks':sql=sql.replace('"','`')
    return sql,params

def execute(v,w,filters=None):
    sql,args=compile_query(v,w,filters)
    if v.get('source_id'):
        from .connectors import remote_query
        rows=remote_query(get('source',v['source_id']),sql,args)
    else:
        with db(v['path'],engine=v['engine']) as c:rows=c.execute(sql,args).fetchmany(501)
    return {'rows':json.loads(dump([list(r) for r in rows])),'sql':sql,'columns':['label','value'] if w.get('dimension') else ['value']}
