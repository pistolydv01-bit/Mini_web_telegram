import os, datetime, requests, ipaddress, threading
from functools import lru_cache
from zoneinfo import ZoneInfo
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
  cols={r["name"] for r in sql(("PRAGMA table_info(visitors)",()))[0]}
  for name,typ in [("location_consent","TEXT DEFAULT 'unset'"),("offer_consent","INTEGER DEFAULT 0"),("first_seen","TEXT"),("last_seen","TEXT"),("browser","TEXT"),("edit_1","INTEGER DEFAULT 0"),("edit_2","INTEGER DEFAULT 0")]:
   if name not in cols:sql((f"ALTER TABLE visitors ADD COLUMN {name} {typ}",()))
  ready=True
def geo(ip):
 try:
  if not ipaddress.ip_address(ip).is_global:return ('Unknown',)*3
 except ValueError:return ('Unknown',)*3
 for url,keys in [('https://ipwho.is/'+ip,('country','region','city')),('https://ipapi.co/'+ip+'/json/',('country_name','region','city'))]:
  try:
   r=requests.get(url,timeout=4);r.raise_for_status(); d=r.json()
   if d.get('success') is False or d.get('error'):continue
   loc=tuple(str(d.get(k) or 'Unknown')[:80] for k in keys)
   if loc[0]!='Unknown':return loc
  except Exception as e:print('Geo lookup:',type(e).__name__,flush=True)
 return ('Unknown',)*3

def now():return datetime.datetime.now(ZoneInfo('Asia/Kolkata'))
def day():return now().date().isoformat()
def visit(vid,ip,device,browser='Unknown'):
 try:
  init(); d=day(); t=now().isoformat(timespec='seconds')
  old=sql(('SELECT country,region,city FROM visitors WHERE id=?',(vid,)))[0]
  loc=tuple(old[0][k] for k in ('country','region','city')) if old and old[0]['country']!='Unknown' else ('Unknown',)*3
  sql(('BEGIN IMMEDIATE',()),('INSERT INTO daily(day,visits) SELECT ?,1 WHERE NOT EXISTS(SELECT 1 FROM visitors WHERE id=? AND day=?) ON CONFLICT(day) DO UPDATE SET visits=visits+1',(d,vid,d)),('INSERT INTO visitors(id,day,country,region,city,device,visits,first_seen,last_seen,browser) VALUES(?,?,?,?,?,?,1,?,?,?) ON CONFLICT(id) DO UPDATE SET visits=visitors.visits+CASE WHEN visitors.day<>excluded.day THEN 1 ELSE 0 END,day=excluded.day,country=excluded.country,region=excluded.region,city=excluded.city,device=excluded.device,last_seen=excluded.last_seen,browser=excluded.browser',(vid,d,*loc,device,t,t,browser)),('COMMIT',()))
 except Exception as e:print('Analytics visit:',type(e).__name__,flush=True)
def completed(vid,mode):
 if mode not in ('edit_1','edit_2','edit_premium'):return
 try:
  init();sql(('BEGIN IMMEDIATE',()),(f'INSERT INTO daily(day,{mode}) VALUES(?,1) ON CONFLICT(day) DO UPDATE SET {mode}={mode}+1',(day(),)),(f'UPDATE visitors SET edits=edits+1'+(f', {mode}={mode}+1' if mode in ('edit_1','edit_2') else '')+' WHERE id=?',(vid,)),('COMMIT',()))
 except Exception as e:print('Analytics edit:',type(e).__name__,flush=True)
def notice():
 init();r=sql(('SELECT enabled,text FROM notice WHERE id=1',()))[0][0];return dict(r,enabled=bool(r['enabled']))
def set_notice(data):
 init();q=[]
 if 'enabled' in data:q.append(('UPDATE notice SET enabled=? WHERE id=1',(int(bool(data['enabled'])),)))
 if 'text' in data:q.append(('UPDATE notice SET text=? WHERE id=1',(str(data['text'])[:2000],)))
 if q:sql(*q)
def stats():
 init();a,b,c,d,e=sql(('SELECT count(*) AS "unique" FROM visitors',()),('SELECT coalesce(sum(visits),0) visits,coalesce(sum(edit_1),0) edit_1,coalesce(sum(edit_2),0) edit_2,coalesce(sum(edit_premium),0) edit_premium FROM daily',()),('SELECT * FROM daily WHERE day=?',(day(),)),('SELECT substr(id,1,10) id,country,region,city,device,edits,visits,first_seen,last_seen,browser,edit_1,edit_2,location_consent,offer_consent FROM visitors ORDER BY last_seen DESC,day DESC LIMIT 20',()),('SELECT country,region,count(*) visitors FROM visitors GROUP BY country,region ORDER BY visitors DESC LIMIT 15',()))
 s={**a[0],**b[0]};s['edits']=sum(s[k] for k in ('edit_1','edit_2','edit_premium'));return dict(s,today=c[0] if c else {},recent=d,regions=e)


def preferences(vid, decision, offer, region=None):
 init()
 sql(('INSERT OR IGNORE INTO visitors(id,day,country,region,city,device) VALUES(?,?,?,?,?,?)',(vid,day(),'Unknown','Unknown','Unknown','Unknown')),('UPDATE visitors SET location_consent=?,offer_consent=? WHERE id=?',(decision,int(offer),vid)))
 if region and decision=='allowed':
  sql(('UPDATE visitors SET country=?,region=?,city=? WHERE id=?',(*region,vid)),)
 elif decision=='denied':
  sql(("UPDATE visitors SET country='Unknown',region='Unknown',city='Unknown' WHERE id=?",(vid,)),)
