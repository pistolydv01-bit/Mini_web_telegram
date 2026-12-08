import os, datetime, requests, ipaddress, threading
from functools import lru_cache
_lock=threading.Lock(); ready=False

def sql(*queries):
 url=os.environ['TURSO_DATABASE_URL'].replace('libsql://','https://').rstrip('/')+'/v2/pipeline'
 def arg(v):
  return {'type':'integer','value':str(v)} if isinstance(v,int) else {'type':'text','value':str(v)}
 payload={'requests':[{'type':'execute','stmt':{'sql':q,'args':[arg(v) for v in a]}} for q,a in queries]+[{'type':'close'}]}
 r=requests.post(url,json=payload,headers={'Authorization':'Bearer '+os.environ['TURSO_AUTH_TOKEN']},timeout=12);r.raise_for_status(); results=r.json()['results']; out=[]
 for item in results[:-1]:
  if item['type']!='ok':raise RuntimeError('Turso query failed')
  res=item['response']['result']; cols=[c['name'] for c in res['cols']];out.append([dict(zip(cols,[int(v['value']) if v['type']=='integer' else v.get('value') for v in row])) for row in res['rows']])
 return out

def init():
 global ready
 with _lock:
  if ready:return
  sql(('CREATE TABLE IF NOT EXISTS visitors(id TEXT PRIMARY KEY, day TEXT, country TEXT, region TEXT, city TEXT, device TEXT, visits INTEGER DEFAULT 0, edits INTEGER DEFAULT 0)',()),('CREATE TABLE IF NOT EXISTS daily(day TEXT PRIMARY KEY, visits INTEGER DEFAULT 0, edit_1 INTEGER DEFAULT 0, edit_2 INTEGER DEFAULT 0, edit_premium INTEGER DEFAULT 0)',()),('CREATE TABLE IF NOT EXISTS notice(id INTEGER PRIMARY KEY, enabled INTEGER DEFAULT 0, text TEXT DEFAULT \'\')',()),('INSERT OR IGNORE INTO notice(id) VALUES(1)',()))
  sql(('CREATE TABLE IF NOT EXISTS web_jobs(id TEXT PRIMARY KEY, expires INTEGER NOT NULL, data TEXT NOT NULL)',()))
  ready=True
@lru_cache(maxsize=512)
def geo(ip):
 try:
  if ipaddress.ip_address(ip).is_global:
   r=requests.get('https://ipwho.is/'+ip,timeout=4).json()
   if r.get('success'):return tuple(str(r.get(k,'Unknown'))[:80] for k in ('country','region','city'))
 except Exception:pass
 return ('Unknown',)*3

def day():return datetime.date.today().isoformat()
def visit(vid,ip,device):
 try:
  init(); loc=geo(ip); d=day()
  sql(('BEGIN IMMEDIATE',()),('INSERT INTO daily(day,visits) SELECT ?,1 WHERE NOT EXISTS(SELECT 1 FROM visitors WHERE id=? AND day=?) ON CONFLICT(day) DO UPDATE SET visits=visits+1',(d,vid,d)),('INSERT INTO visitors(id,day,country,region,city,device,visits) VALUES(?,?,?,?,?,?,1) ON CONFLICT(id) DO UPDATE SET day=excluded.day,visits=visitors.visits+1 WHERE visitors.day<>excluded.day',(vid,d,*loc,device)),('COMMIT',()))
 except Exception as e:print('Analytics visit:',type(e).__name__,flush=True)
def completed(vid,mode):
 if mode not in ('edit_1','edit_2','edit_premium'):return
 try:
  init();sql(('BEGIN IMMEDIATE',()),(f'INSERT INTO daily(day,{mode}) VALUES(?,1) ON CONFLICT(day) DO UPDATE SET {mode}={mode}+1',(day(),)),('UPDATE visitors SET edits=edits+1 WHERE id=?',(vid,)),('COMMIT',()))
 except Exception as e:print('Analytics edit:',type(e).__name__,flush=True)
def notice():
 init();r=sql(('SELECT enabled,text FROM notice WHERE id=1',()))[0][0];return dict(r,enabled=bool(r['enabled']))
def set_notice(data):
 init();q=[]
 if 'enabled' in data:q.append(('UPDATE notice SET enabled=? WHERE id=1',(int(bool(data['enabled'])),)))
 if 'text' in data:q.append(('UPDATE notice SET text=? WHERE id=1',(str(data['text'])[:2000],)))
 if q:sql(*q)
def stats():
 init();a,b,c,d,e=sql(('SELECT count(*) AS "unique" FROM visitors',()),('SELECT coalesce(sum(visits),0) visits,coalesce(sum(edit_1),0) edit_1,coalesce(sum(edit_2),0) edit_2,coalesce(sum(edit_premium),0) edit_premium FROM daily',()),('SELECT * FROM daily WHERE day=?',(day(),)),('SELECT substr(id,1,10) id,country,region,city,device,edits FROM visitors ORDER BY day DESC LIMIT 20',()),('SELECT country,region,count(*) visitors FROM visitors GROUP BY country,region ORDER BY visitors DESC LIMIT 15',()))
 s={**a[0],**b[0]};s['edits']=sum(s[k] for k in ('edit_1','edit_2','edit_premium'));return dict(s,today=c[0] if c else {},recent=d,regions=e)
