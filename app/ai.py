from .core import *
from .query import isnum
import httpx

def mode():return os.environ.get('ATLAS_AI_MODE','mock')
def call_ai(system,data):
    if os.environ.get('ATLAS_ALLOW_REMOTE_AI','false').lower()!='true':raise ValueError('Remote AI is disabled; explicit data egress approval is required')
    key=os.environ.get('DEEPSEEK_API_KEY');
    if not key:raise ValueError('DEEPSEEK_API_KEY is not configured')
    url=os.environ.get('DEEPSEEK_BASE_URL','https://api.deepseek.com').rstrip('/')+'/chat/completions'
    if not url.startswith('https://'):raise ValueError('AI endpoint must use HTTPS')
    with httpx.Client(timeout=90) as c:
        r=c.post(url,headers={'Authorization':'Bearer '+key},json={'model':os.environ.get('DEEPSEEK_MODEL','deepseek-chat'),'messages':[{'role':'system','content':system},{'role':'user','content':dump(data)}],'response_format':{'type':'json_object'},'max_tokens':5000})
        if r.status_code!=200:raise ValueError(f'AI provider returned HTTP {r.status_code}')
        try:return json.loads(r.json()['choices'][0]['message']['content'])
        except (KeyError,ValueError,TypeError,IndexError):raise ValueError('AI returned invalid JSON; revise or retry')

def make_plan(prompt,v,previous=None):
    if mode()=='deepseek':
        proposal=call_ai((Path(__file__).parent.parent/'prompts/planner.md').read_text(),{'request':prompt,'tables':v['tables'],'previous_plan':previous})
        # The join declaration is authoritative for the query's base table.
        # Some provider responses put the right table in widget.table even
        # though the declared join starts from the left table; normalize that
        # structural mismatch before the server-side safety validation.
        if isinstance(proposal,dict):
            for widget in proposal.get('widgets',[]):
                join=widget.get('join') if isinstance(widget,dict) else None
                if isinstance(join,dict) and isinstance(join.get('left_table'),str):
                    widget['table']=join['left_table']
        return proposal
    # Deterministic local demo, not an LLM. Exact table/column matching only.
    low=prompt.lower(); tables=[t for t in v['tables'] if t['name'].lower() in low] or v['tables'][:1]; ws=[]
    def widget(t,kind,agg,field='*',dim=None,title=None,**kw):
        return dict(id=uid(),title=title or f'{agg.replace("_"," ").title()} {field if field!="*" else t}',kind=kind,table=t,field=field,agg=agg,dimension=dim,visible=True,**kw)
    if previous and re.search(r'\b(remove|hide)\b',low):
        ws=[w for w in previous['widgets'] if not (w['title'].lower() in low or ('risk' in low and 'risk' in w['title'].lower()))]
        return dict(title=previous['title'],summary='Revised widget selection.',widgets=ws,questions=[])
    for t in tables:
        n=t['name'];cols=t['columns'];nums=[c['name'] for c in cols if isnum(c['type']) and not c['name'].lower().endswith('_id')]; dims=[c['name'] for c in cols if not isnum(c['type']) and not c['name'].lower().endswith(('_id','_ref')) and c['name'].lower()!='id']; chosen=next((x for x in nums if x.lower() in low),nums[0] if nums else None)
        ws.append(widget(n,'KPI','COUNT',title=f'{n} records'))
        if chosen:ws.append(widget(n,'KPI','SUM',chosen,title='Total '+chosen.replace('_',' ').title()))
        if dims:
            d=next((x for x in dims if x.lower() in low),dims[0]);ws.append(widget(n,'BAR','SUM' if chosen else 'COUNT',chosen or '*',d,title=f'{n} by {d}'))
    questions=[]
    if re.search(r'\bjoin\b',low) and not re.search(r'\b(no|without|do not|don.t)\s+(automatically\s+)?join\b',low):
        m=re.search(r'([\w ]+)\.([\w]+)\s*=\s*([\w ]+)\.([\w]+)',prompt)
        # Prefer explicit qualified keys, allowing surrounding prose.
        found=None
        for a,b in itertools.permutations(v['tables'],2):
            for x,y in itertools.product(a['columns'],b['columns']):
                if re.search(re.escape(a['name']+'.'+x['name'])+r'\s*=\s*'+re.escape(b['name']+'.'+y['name']),prompt,re.I):found=(a,b,x,y);break
            if found:break
        if found:
            a,b,x,y=found;j=dict(left_table=a['name'],right_table=b['name'],left_column=x['name'],right_column=y['name'],type='LEFT')
            dim=next((c['name'] for c in b['columns'] if c['name']!=y['name'] and c['name'].lower() in low),next((c['name'] for c in b['columns'] if c['name']!=y['name']),y['name']))
            f=next((c['name'] for c in a['columns'] if isnum(c['type']) and c['name'].lower() in low and c['name']!=x['name']),None)
            ws.append(widget(a['name'],'BAR','SUM' if f else 'COUNT',f or '*',b['name']+'.'+dim,title=f'{a["name"]} by {dim}',join=j))
        else:questions.append('Specify the join keys as Table.column = Table.column in local demo mode.')
    if previous and 'add' in low:
        existing={(w['table'],w['kind'],w['agg'],w['field'],w.get('dimension')) for w in previous['widgets']}
        ws=previous['widgets']+[w for w in ws if (w['table'],w['kind'],w['agg'],w['field'],w.get('dimension')) not in existing]
    return dict(title='Data overview' if not previous else previous['title'],summary='Local deterministic plan based on matching table names and available field types. Review business definitions before approval.',widgets=ws[:20],questions=questions)

def notes(t,c):
    if mode()=='deepseek':
        result=call_ai('Return JSON exactly as {"notes":"..."}. Generate one concise, non-empty English note for this column. Infer cautiously from metadata, state uncertainty where needed, and do not invent business definitions.',{'table':t['name'],'column':c,'other_columns':[x['name'] for x in t['columns']]})
        text=result.get('notes') if isinstance(result,dict) else None
        if not isinstance(text,str) or not text.strip():raise ValueError('AI returned empty notes; retry')
        return text.strip()
    return f"{c['name'].replace('_',' ').capitalize()} in {t['name']}; stored as {c['type']}. Confirm its business definition, units and allowed aggregation with the data owner."
