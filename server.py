import re
import os,time,hmac,hashlib,json,secrets,threading
from urllib.parse import parse_qsl
from flask import Flask,request,jsonify,send_file,make_response
import requests,io
import analytics
import rewards
from flask import g
ADMIN=int(os.environ["ADMIN_CHAT_IDS"].split(",")[0])

app=Flask(__name__); app.config['MAX_CONTENT_LENGTH']=12*1024*1024
TOKEN=os.environ['TELEGRAM_TOKEN']; KEY=os.environ['WORKER_KEY']; jobs={}; lock=threading.Lock()
TTL=7200
restored=False
dirty=set()
def expiry(j):return j.get('expires',j['created']+86400)
def persist(jid):
 j=jobs[jid]; dirty.add(jid)
 try:
  analytics.init(); analytics.sql(('INSERT INTO web_jobs(id,expires,data) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET expires=excluded.expires,data=excluded.data',(jid,int(expiry(j)),json.dumps(j))))
  if j.get("token") and j["state"] in ("done","failed","cancelled"):rewards.settle(jid,j["state"]=="done")
  dirty.discard(jid)
 except Exception:app.logger.warning('Job persistence unavailable')
def recover():
 global restored
 if not restored:
  try:
   analytics.init(); rows=analytics.sql(('SELECT id,data FROM web_jobs WHERE expires>?',(int(time.time()),)))[0]
   for row in rows:jobs.setdefault(row['id'],json.loads(row['data']))
   restored=True
  except Exception:return
 for jid in list(dirty):
  if jid in jobs:persist(jid)
 for jid in list(jobs):
  if expiry(jobs[jid])<=time.time():jobs.pop(jid);dirty.discard(jid)
def fail_stale():
 now=time.time()
 for jid,j in list(jobs.items()):
  if j['state'] not in ('queued','running','uploading'):continue
  age=now-j.get('updated',j['created'])
  if age>({'uploading':90,'queued':3600,'running':420}[j['state']]) or (j['state']=='running' and now-j['created']>900):
   j.update(state='failed',pct=0,message='Processing timeout',expires=now+TTL);persist(jid)
def owner_id():
 uid=user();return str(uid) if uid else visitor()
@app.before_request
def recover_jobs():
 if request.path.startswith('/api/jobs') or request.path in ('/api/claim',) or request.path.startswith('/api/update/'):
  with lock:recover();fail_stale()
@app.after_request
def no_cache(r):
 if request.path.startswith('/api/jobs'):r.headers['Cache-Control']='no-store'
 return r
@app.get('/api/jobs/current')
def current_job():
 owner=owner_id()
 if not owner:return jsonify(id=None)
 with lock:
  matches=[(k,j) for k,j in jobs.items() if j.get('owner')==owner and j['mode']!='action' and expiry(j)>time.time()]
  if not matches:return jsonify(id=None)
  k,j=max(matches,key=lambda x:x[1]['created']);return jsonify(id=k)
def user():
 raw=request.headers.get('X-Telegram-Init','')
 if not raw:
  ticket=request.headers.get('X-Browser-Ticket','')
  try:
   uid,expiry,sig=ticket.split('.')
   expected=hmac.new(KEY.encode(),f'{uid}.{expiry}'.encode(),hashlib.sha256).hexdigest()
   if int(expiry)>time.time() and hmac.compare_digest(sig,expected):return int(uid)
  except Exception:pass
  return None

 d=dict(parse_qsl(request.headers.get('X-Telegram-Init',''),keep_blank_values=True)); sig=d.pop('hash',''); secret=hmac.new(b'WebAppData',TOKEN.encode(),hashlib.sha256).digest(); check='\n'.join(f'{k}={v}' for k,v in sorted(d.items()))
 if not hmac.compare_digest(sig,hmac.new(secret,check.encode(),hashlib.sha256).hexdigest()): return None
 try:
  if abs(time.time()-int(d['auth_date']))>86400:return None
  return int(json.loads(d['user'])['id'])
 except Exception:return None
def worker():return getattr(g,'web_admin',False) or hmac.compare_digest(request.headers.get('X-Worker-Key',''),KEY)
def api(method,**kw):
 r=requests.post(f'https://api.telegram.org/bot{TOKEN}/{method}',timeout=45,**kw); r.raise_for_status(); return r.json()['result']
@app.get('/')
def home():
 try: design=appearance().get('design','1')
 except Exception: design='1'
 r=send_file('design2.html' if design=='2' else 'index.html',max_age=0)
 r.headers['Cache-Control']='no-store'
 return r
def visitor():
 v=request.cookies.get('visitor',''); sig=request.cookies.get('visitor_sig','')
 if v and hmac.compare_digest(sig,hmac.new(KEY.encode(),v.encode(),hashlib.sha256).hexdigest()):return v
 return None
@app.get('/api/visit')
def visit():
 v=visitor() or secrets.token_hex(16)
 r=jsonify(ok=True); opts=dict(httponly=True,secure=True,samesite='Lax',max_age=31536000)
 r.set_cookie('visitor',v,**opts);r.set_cookie('visitor_sig',hmac.new(KEY.encode(),v.encode(),hashlib.sha256).hexdigest(),**opts)
 ip=request.headers.get('X-Forwarded-For',request.remote_addr or '').split(',')[-1].strip()
 ua=request.user_agent.string; device='Android' if 'Android' in ua else 'iPhone' if 'iPhone' in ua else 'Other'
 browser='Edge' if 'Edg' in ua else 'Firefox' if 'Firefox' in ua else 'Chrome' if 'Chrome' in ua else 'Safari' if 'Safari' in ua else 'Unknown'
 threading.Thread(target=analytics.visit,args=(v,ip,device,browser),daemon=True).start();return r
def appearance():
 analytics.init()
 analytics.sql(('CREATE TABLE IF NOT EXISTS appearance(k TEXT PRIMARY KEY,v TEXT NOT NULL)',()))
 return {r['k']:r['v'] for r in analytics.sql(('SELECT k,v FROM appearance',()))[0]}
@app.get('/api/appearance')
def public_appearance():
 try:
  d=appearance();return jsonify(design=d.get('design','1'),theme=d.get('theme','original'),left=d.get('left',''),right=d.get('right',''))
 except Exception:return jsonify(error='Unavailable'),503
@app.post('/api/admin/appearance')
def admin_appearance():
 if not worker():return '',403
 d=request.json or {};k=d.get('key');v=d.get('value')
 if k=='theme':
  if v not in ('original','green','blue','purple','red'):return '',400
 elif k=='design':
  if v not in ('1','2'):return '',400
 elif k in ('left','right'):
  if not isinstance(v,str) or len(v)>512:return '',400
  if v:api('getFile',json={'file_id':v})
 else:return '',400
 appearance();analytics.sql(('INSERT INTO appearance(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v',(k,v)));return jsonify(ok=True)
@app.get('/api/banner/<side>')
def banner(side):
 if side not in ('left','right'):return '',404
 fid=appearance().get(side)
 if not fid:return '',404
 path=api('getFile',json={'file_id':fid})['file_path'];r=requests.get(f'https://api.telegram.org/file/bot{TOKEN}/{path}',timeout=30);r.raise_for_status()
 return send_file(io.BytesIO(r.content),mimetype='image/jpeg',max_age=300)
@app.get('/api/notice')
def notice():
 try:return jsonify(analytics.notice())
 except Exception:return jsonify(enabled=False,text=''),503
@app.get('/api/admin/notice')
def worker_notice():
 if not worker():return '',403
 return jsonify(analytics.notice())
@app.post('/api/admin/notice-preview')
def create_notice_preview():
 if not worker():return '',403
 raw=str((request.json or {}).get('html',''))
 if len(raw)>55000:return jsonify(error='HTML too long'),400
 token=secrets.token_urlsafe(24)
 analytics.sql(('CREATE TABLE IF NOT EXISTS notice_previews(token TEXT PRIMARY KEY, expires INTEGER, html TEXT)',()),('DELETE FROM notice_previews WHERE expires<?',(int(time.time()),)),('INSERT INTO notice_previews VALUES(?,?,?)',(token,int(time.time())+900,raw)))
 return jsonify(path='/notice-preview/'+token)
@app.get('/notice-preview/<token>')
def notice_preview(token):
 rows=analytics.sql(('SELECT html FROM notice_previews WHERE token=? AND expires>?',(token,int(time.time())) ,))[0]
 if not rows:return 'Preview expired',404
 import html as html_lib
 doc='<meta charset="utf-8"><style>body{margin:0;background:#131a20;color:white;font-family:system-ui}*{box-sizing:border-box}</style>'+rows[0]['html']
 response=make_response('<meta name="viewport" content="width=device-width,initial-scale=1"><body style="background:#101820;color:white;text-align:center"><p>Draft Preview</p><iframe sandbox="" style="width:95%;height:75vh;border:1px solid #22c55e" srcdoc="'+html_lib.escape(doc,quote=True)+'"></iframe></body>')
 response.headers['Content-Security-Policy']="default-src 'none'; style-src 'unsafe-inline'; img-src data:; frame-src 'self'; base-uri 'none'; form-action 'none'"
 response.headers['Cache-Control']='no-store'
 return response
@app.post('/api/admin/notice')
def admin_notice():
 if not worker():return '',403
 try:
  d=request.json or {};analytics.set_notice({k:v for k,v in d.items() if k in ('enabled','text')});return jsonify(ok=True)
 except Exception as e:
  app.logger.error('Turso admin failure: %s; upstream HTTP %s',type(e).__name__,getattr(getattr(e,'response',None),'status_code',None))
  return jsonify(error='Turso unavailable'),503
@app.get('/api/admin/stats')
def admin_stats():
 if not worker():return '',403
 try:return jsonify(analytics.stats())
 except Exception as e:
  app.logger.error('Turso admin failure: %s; upstream HTTP %s',type(e).__name__,getattr(getattr(e,'response',None),'status_code',None))
  return jsonify(error='Turso unavailable'),503
@app.get('/api/session')
def session():
 uid=user()
 return jsonify(uid=uid),200 if uid else 401
worker_status={"seen":0,"busy":False}
heartbeat_lock=threading.Lock()
@app.post('/api/worker-status')
def heartbeat():
 if not worker():return '',403
 d=request.json or {}
 with heartbeat_lock:worker_status.update(seen=time.time(),busy=bool(d.get('busy')),started=float(d.get('started',0)),est=int(d.get('est',60)),mode=str(d.get('mode',''))[:60])
 return jsonify(ok=True)
@app.get('/api/busy')
def busy_status():
 with heartbeat_lock:w=dict(worker_status)
 pending=[j for j in jobs.copy().values() if j['state'] in ('queued','running','uploading') and j['mode']!='action']; running=next((j for j in pending if j['state']=='running'),None)
 c=dict(service_cache or SERVICE_DEFAULT)
 if time.monotonic()-service_cache_at>=5 and not service_lock.locked():threading.Thread(target=service_settings,daemon=True).start()
 online=service_online(c,w) if service_cache is not None else None
 elapsed=max(0,int(time.time()-w.get('started',time.time()))) if w.get('busy') else 0
 return jsonify(**c,online=online,busy=bool(pending or (online and w['busy'])),elapsed=elapsed,est=w.get('est',60),mode=w.get('mode',''),pct=running['pct'] if running else None,queued=len(pending))
@app.post('/api/jobs')
def create():
 uid=user(); vid=visitor(); owner=str(uid) if uid else vid; mode=request.form.get('mode'); f=request.files.get('photo')
 if not service_online(service_settings()):return jsonify(error='Server offline',offline=True),503
 if not owner:return jsonify(error='Reload website'),401
  
 if not uid and mode=='edit_premium':return jsonify(error='Premium requires Telegram'),400
 uid=uid or ADMIN
 if mode not in ('edit_1','edit_2','edit_premium') or not f:return jsonify(error='Invalid photo/mode'),400
 with lock:
  for k in list(jobs):
   if expiry(jobs[k])<=time.time():del jobs[k]
  existing=next((k for k,j in jobs.items() if j.get('owner')==owner and j['state'] in ('queued','running','uploading','manual')),None)
  if existing:return jsonify(id=existing)
  if not service_online(service_settings()):return jsonify(error='Server offline',offline=True),503
  if len([j for j in jobs.values() if j['state'] in ('queued','running','uploading')])>=20:return jsonify(error='Queue full'),429
  if any(j.get('owner')==owner and j['state'] in ('queued','running','uploading') for j in jobs.values()):return jsonify(error='Previous job pending'),409
  jid=secrets.token_urlsafe(18)
  charge = mode in ("edit_1","edit_2") and appearance().get("design","1")=="2"
  if charge and not rewards.reserve(owner,jid):return jsonify(error="टोकन समाप्त — दोस्तों को Invite करें"),402
  jobs[jid]=dict(uid=uid,owner=owner,vid=vid,mode=mode,state='uploading',pct=0,created=time.time(),token=charge)
  persist(jid)
 try:
  msg=api('sendPhoto',data={'chat_id':uid,'caption':'Mini App: '+mode},files={'photo':(f.filename,f.stream,f.mimetype)})
  with lock:
   if jobs[jid]['state']!='uploading':return jsonify(id=jid)
   jobs[jid].update(state='queued',file_id=msg['photo'][-1]['file_id'],pct=5,updated=time.time());persist(jid)
 except Exception:
  with lock:
   if jobs[jid]['state']=='uploading':jobs[jid].update(state='failed',pct=0,message='Telegram upload failed',expires=time.time()+TTL);persist(jid)
  return jsonify(id=jid)
 return jsonify(id=jid)
@app.get('/api/jobs/<jid>')
def status(jid):
 uid=user(); owner=str(uid) if uid else visitor(); j=jobs.get(jid)
 if not owner or not j or j.get('owner')!=owner:return jsonify(error='Not found'),404
 return jsonify(state=j['state'],pct=j['pct'],message=j.get('message',''),created=j['created'],mode=j['mode'],expires=j.get('expires'))
@app.post('/api/jobs/<jid>/cancel')
def cancel_job(jid):
 owner=owner_id()
 with lock:
  j=jobs.get(jid)
  if not owner or not j or j.get('owner')!=owner:return jsonify(error='Not found'),404
  if j['mode'] not in ('edit_1','edit_2'):return jsonify(error='Unsupported mode'),409
  if j['state']=='cancelled':return jsonify(state='cancelled')
  if j['state'] not in ('uploading','queued','running'):return jsonify(error='Job already finished'),409
  j.update(state='cancelled',pct=0,message='Cancelled by user',expires=time.time()+TTL)
  j.pop('file_id',None);j.pop('result',None);persist(jid)
  return jsonify(state='cancelled')
@app.get('/api/jobs/<jid>/worker-state')
def worker_state(jid):
 if not worker():return '',403
 with lock:
  j=jobs.get(jid)
  return jsonify(state=j['state'] if j else 'missing')
@app.get('/api/jobs/<jid>/image')
def result(jid):
 uid=user(); owner=str(uid) if uid else visitor(); j=jobs.get(jid)
 if not owner or not j or j.get('owner')!=owner or not j.get('result') or j['state']!='done' or expiry(j)<=time.time():return '',404
 p=api('getFile',json={'file_id':j['result']})['file_path']; r=requests.get(f'https://api.telegram.org/file/bot{TOKEN}/{p}',timeout=45);r.raise_for_status();return send_file(io.BytesIO(r.content),mimetype='image/jpeg',download_name='edited.jpg')
@app.post('/api/claim')
def claim():
 if not worker():return '',403
 with lock:
  for jid,j in jobs.items():
   if j['state']=='queued':j.update(state='running',pct=8,updated=time.time());persist(jid);return jsonify(id=jid,**j)
 return jsonify({})
@app.post('/api/update/<jid>')
def update(jid):
 if not worker():return '',403
 with lock:
  if jid not in jobs:return '',404
  j=jobs[jid]; was=j['state']
  if was in ('done','failed','cancelled'):return jsonify(ok=True,terminal=True)
  j['updated']=time.time(); jobs[jid].update({k:v for k,v in request.json.items() if k in ('state','pct','result','message')})
  if j['state']=='failed':j['pct']=0
  if j['state'] in ('done','failed','cancelled') and was not in ('done','failed','cancelled'):j['expires']=time.time()+TTL
  persist(jid)
  if was!='done' and j['state']=='done' and j.get('vid') and j.get('result'):threading.Thread(target=analytics.completed,args=(j['vid'],j['mode']),daemon=True).start()
 return jsonify(ok=True)
@app.post('/api/action')
def action():
 uid=user(); d=request.json or {}
 if not uid:return '',401
 if d.get('action') not in ('buy_plan','open_reviews'):return '',400
 with lock:
  jid=secrets.token_urlsafe(18);jobs[jid]=dict(uid=uid,mode='action',payload=d,state='queued',pct=0,created=time.time())
 return jsonify(ok=True)

# Periodic removal of expired metadata (while Render is awake).
def cleanup():
 while True:
  time.sleep(300)
  try:
   with lock:recover();fail_stale()
   analytics.init();analytics.sql(('DELETE FROM web_jobs WHERE expires<=?',(int(time.time()),)))
  except Exception:pass
threading.Thread(target=cleanup,daemon=True).start()

@app.post('/api/rewards')
def reward_wallet():
 if appearance().get("design","1")!="2":return jsonify(enabled=False),403
 owner=owner_id()
 if not owner:return '',401
 return jsonify(rewards.wallet(owner,str((request.json or {}).get('ref',''))[:64]))
@app.route('/api/admin/rewards',methods=['GET','POST'])
def admin_rewards():
 if not worker():return '',403
 s=rewards.settings()
 if request.method=='POST':
  d=request.json or {};k=d.get('key');v=d.get('value')
  if k not in s or type(v)!=int or not (0 if k in ('enabled','daily') else 1)<=v<=(1 if k=='enabled' else 100):return '',400
  analytics.sql(('INSERT INTO reward_settings VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v',(k,v)))
  s=rewards.settings()
 return jsonify(s)


def review_init():
 analytics.sql(("CREATE TABLE IF NOT EXISTS review_pairs(file_id TEXT PRIMARY KEY,before_id TEXT NOT NULL)",()))
 analytics.sql(('CREATE TABLE IF NOT EXISTS website_reviews(id INTEGER PRIMARY KEY AUTOINCREMENT, file_id TEXT UNIQUE NOT NULL, note TEXT NOT NULL)',()))
@app.route('/api/admin/reviews',methods=['POST'])
def admin_reviews():
 if not worker():return '',403
 d=request.json or {};review_init()
 if d.get('action')=='sync':
  items=d.get('items',[])
  if not isinstance(items,list) or len(items)>200:return '',400
  queries=[('BEGIN IMMEDIATE',()),('DELETE FROM website_reviews',()),('DELETE FROM review_pairs',())]
  for item in items:
   fid=item.get('file_id','');note=item.get('note','')
   if not isinstance(fid,str) or not fid or len(fid)>512:return '',400
   queries.append(('INSERT OR IGNORE INTO website_reviews(file_id,note) VALUES(?,?)',(fid,str(note)[:1000])))
   before=item.get('before_id','')
   if before and isinstance(before,str) and len(before)<=512:queries.append(('INSERT OR REPLACE INTO review_pairs VALUES(?,?)',(fid,before)))
  analytics.sql(*queries,('COMMIT',()));return jsonify(ok=True)
 return '',400
@app.get('/api/reviews')
def website_reviews():
 review_init();return jsonify(analytics.sql(('SELECT id,note,CASE WHEN before_id IS NULL THEN 0 ELSE 1 END AS paired FROM website_reviews LEFT JOIN review_pairs USING(file_id) ORDER BY id DESC LIMIT 200',()))[0])
@app.get('/api/reviews/<int:rid>/image')
def website_review_image(rid):
 review_init();rows=analytics.sql(('SELECT file_id FROM website_reviews WHERE id=?',(rid,)))[0]
 if not rows:return '',404
 fid=rows[0]['file_id']
 if request.args.get('side')=='before':
  pair=analytics.sql(('SELECT before_id FROM review_pairs WHERE file_id=?',(fid,)))[0]
  if not pair:return '',404
  fid=pair[0]['before_id']
 path=api('getFile',json={'file_id':fid})['file_path']
 r=requests.get(f'https://api.telegram.org/file/bot{TOKEN}/{path}',timeout=30);r.raise_for_status()
 return send_file(io.BytesIO(r.content),mimetype='image/jpeg',max_age=60)

@app.route('/api/admin/wallets',methods=['GET','POST'])
def admin_wallets():
 if not worker():return '',403
 rewards.init()
 if request.method=='POST':
  d=request.json or {};owner=str(d.get('id',''));amount=d.get('amount')
  if not owner or type(amount)!=int or not 1<=abs(amount)<=1000000:return '',400
  if not analytics.sql(('SELECT id FROM wallets WHERE id=?',(owner,)))[0]:return '',404
  daily=rewards.settings()['daily']; day=analytics.day()
  queries=[('BEGIN IMMEDIATE',()),('UPDATE wallets SET day=?,free=? WHERE id=? AND day<>?',(day,daily,owner,day))]
  if amount>0:queries.append(('UPDATE wallets SET bonus=bonus+? WHERE id=? RETURNING id',(amount,owner)))
  else:
   n=-amount
   queries.append(('UPDATE wallets SET free=free-max(0,?-bonus),bonus=max(0,bonus-?) WHERE id=? AND free+bonus>=? RETURNING id',(n,n,owner,n)))
  result=analytics.sql(*queries,('COMMIT',()))
  if not result[2]:return jsonify(error='Insufficient balance'),409
  return jsonify(rewards.wallet(owner))
 owner=request.args.get('id','');page=max(0,min(100000,int(request.args.get('page','0'))))
 totals=analytics.sql(('SELECT count(*) users,coalesce(sum(referrals),0) referrals FROM wallets',()))[0][0]
 rows=analytics.sql(('SELECT id,referrals,bonus,CASE WHEN day=? THEN free ELSE ? END AS free FROM wallets WHERE (length(?)=0 OR id=?) ORDER BY referrals DESC,id LIMIT 10 OFFSET ?',(analytics.day(),rewards.settings()['daily'],owner,owner,page*10)))[0]
 return jsonify(totals=totals,rows=rows,page=page)


# Browser administration: separate password, signed short-lived session, CSRF header.
from flask import session as admin_session
app.secret_key=hmac.new(KEY.encode(),b'web-admin-session-v1',hashlib.sha256).hexdigest()
app.config.update(SESSION_COOKIE_SECURE=True,SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE='Strict',SESSION_COOKIE_NAME='studio_admin')
def admin_ok():
 password=os.environ.get('ADMIN_PASSWORD','')
 return len(password)>=12 and admin_session.get('admin_until',0)>time.time() and hmac.compare_digest(admin_session.get('password_tag',''),hmac.new(KEY.encode(),password.encode(),hashlib.sha256).hexdigest())
@app.get('/admin')
def web_admin_page():
 r=send_file('admin.html',max_age=0);r.headers['Cache-Control']='no-store';return r
@app.get('/admin/banner.png')
def web_admin_banner():return send_file('admin-banner.png',max_age=3600)
@app.post('/admin/api/login')
def web_admin_login():
 password=os.environ.get('ADMIN_PASSWORD',''); supplied=str((request.get_json(silent=True) or {}).get('password',''))
 if request.headers.get('X-Admin-Request')!='1':return '',403
 if len(password)<12:return jsonify(error='ADMIN_PASSWORD must have at least 12 characters'),503
 if not hmac.compare_digest(password.encode(),supplied.encode()):time.sleep(1);return jsonify(error='Wrong password'),401
 admin_session.clear();admin_session['admin_until']=time.time()+3600;admin_session['password_tag']=hmac.new(KEY.encode(),password.encode(),hashlib.sha256).hexdigest();return jsonify(ok=True)
@app.route('/admin/api/<action>',methods=['GET','POST'])
def web_admin_api(action):
 if not admin_ok():return jsonify(error='Login required'),401
 if request.headers.get('X-Admin-Request')!='1':return '',403
 g.web_admin=True
 if action=='logout' and request.method=='POST':admin_session.clear();return jsonify(ok=True)
 if action=='stats' and request.method=='GET':return admin_stats()
 if action=='metrics' and request.method=='GET':return referral_metrics()
 if action=='wallets':return admin_wallets()
 if action=='service':return admin_service()
 if action=='profile':return admin_profile()
 if action=='rewards':return admin_rewards()
 if action=='appearance':return jsonify(appearance()) if request.method=='GET' else admin_appearance()
 if action=='notice':return jsonify(analytics.notice()) if request.method=='GET' else admin_notice()
 if action=='reviews' and request.method=='GET':return website_reviews()
 if action=='review-delete' and request.method=='POST':
  rid=int(request.json['id']);review_init();analytics.sql(('BEGIN IMMEDIATE',()),('DELETE FROM review_pairs WHERE file_id=(SELECT file_id FROM website_reviews WHERE id=?)',(rid,)),('DELETE FROM website_reviews WHERE id=?',(rid,)),('COMMIT',()));return jsonify(ok=True)
 if action=='review-upload' and request.method=='POST':
  ids=[]
  for side in ('before','after'):
   f=request.files.get(side)
   if not f or f.mimetype not in ('image/jpeg','image/png','image/webp'):return jsonify(error='Choose both images'),400
   result=api('sendPhoto',data={'chat_id':ADMIN,'caption':'Website review '+side},files={'photo':(f.filename,f.stream,f.mimetype)})
   ids.append(result['photo'][-1]['file_id'])
  review_init();analytics.sql(('BEGIN IMMEDIATE',()),('INSERT OR IGNORE INTO website_reviews(file_id,note) VALUES(?,?)',(ids[1],request.form.get('note','')[:1000])),('INSERT OR REPLACE INTO review_pairs VALUES(?,?)',(ids[1],ids[0])),('COMMIT',()));return jsonify(ok=True)
 return '',404


def event_init():
 analytics.sql(('CREATE TABLE IF NOT EXISTS referral_events(id TEXT PRIMARY KEY, kind TEXT NOT NULL, owner TEXT NOT NULL, ref TEXT NOT NULL, day TEXT NOT NULL)',()))
@app.post('/api/referral-event')
def referral_event():
 owner=owner_id(); d=request.json or {}; kind=d.get('kind'); eid=str(d.get('id','')); ref=str(d.get('ref',''))[:64]
 if not owner or kind not in ('open','share') or not re.fullmatch(r'[a-f0-9-]{16,64}',eid):return '',400
 if appearance().get('design','1')!='2':return '',403
 event_init();rewards.init()
 if kind=='open' and not analytics.sql(('SELECT id FROM wallets WHERE id=?',(ref,)))[0]:return '',400
 analytics.sql(('INSERT OR IGNORE INTO referral_events VALUES(?,?,?,?,?)',(eid,kind,owner,ref if kind=='open' else owner,analytics.day())))
 return jsonify(ok=True)
def referral_metrics():
 event_init();rewards.init();analytics.init()
 a,b,c=analytics.sql(("SELECT kind,count(*) n,count(DISTINCT owner) people FROM referral_events GROUP BY kind",()),("SELECT coalesce(sum(bonus+CASE WHEN day=? THEN free ELSE ? END),0) balance,coalesce(sum(referrals),0) referrals FROM wallets",(analytics.day(),rewards.settings()['daily'])),("SELECT count(*) spent FROM token_holds WHERE state='spent'",()))
 return jsonify(events={r['kind']:r for r in a},**b[0],**c[0])


SERVICE_DEFAULT={'mode':'auto','retry':7,'whatsapp':'','message':'नमस्ते, सर्वर कब चालू होगा?','html':'<h2 style="color:#ff5555">🚨 SERVER OFFLINE</h2><p>अभी फोटो एडिटिंग सर्वर बंद है।</p>'}
service_cache=None
service_cache_at=0
service_lock=threading.Lock()
def service_settings():
 global service_cache,service_cache_at
 if time.monotonic()-service_cache_at<5:return dict(service_cache or SERVICE_DEFAULT)
 if not service_lock.acquire(blocking=False):
  return dict(service_cache or SERVICE_DEFAULT)
 try:
  try:
   rows=analytics.sql(('CREATE TABLE IF NOT EXISTS service_config(k TEXT PRIMARY KEY,v TEXT NOT NULL)',()),('SELECT k,v FROM service_config',()))[1]
   service_cache=dict(SERVICE_DEFAULT,**{r['k']:json.loads(r['v']) for r in rows})
  except Exception:
   app.logger.warning('Service settings unavailable; using last known settings')
  service_cache_at=time.monotonic()
  return dict(service_cache or SERVICE_DEFAULT)
 finally:service_lock.release()
def service_online(c,w=None):
 w=worker_status if w is None else w
 return c['mode']!='offline' and (time.time()-w['seen']<9 or (w.get('busy') and time.time()-w['seen']<30))
@app.get('/api/service')
def public_service():
 c=service_settings();return jsonify(**c,online=service_online(c))
@app.route('/api/admin/service',methods=['GET','POST'])
def admin_service():
 global service_cache
 if not worker():return '',403
 c=service_settings()
 if request.method=='POST':
  d=request.get_json() or {};k=d.get('key');v=d.get('value')
  if k=='whatsapp' and isinstance(v,str):
   v=re.sub(r'[\s()+-]','',v)
   if re.fullmatch(r'[6-9][0-9]{9}',v):v='91'+v
  valid=(k=='mode' and v in ('auto','online','offline')) or (k=='retry' and type(v)==int and 1<=v<=168) or (k=='whatsapp' and isinstance(v,str) and (not v or re.fullmatch(r'[1-9][0-9]{7,14}',v))) or (k in ('message','html') and isinstance(v,str) and len(v)<=(1000 if k=='message' else 50000))
  if not valid:return jsonify(error='Invalid setting'),400
  analytics.sql(('INSERT INTO service_config VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v',(k,json.dumps(v,ensure_ascii=False))))
  with service_lock:service_cache=None
  c=service_settings()
 return jsonify(**c,online=service_online(c))
def profile_init():
 analytics.sql(('CREATE TABLE IF NOT EXISTS user_profiles(id TEXT PRIMARY KEY,name TEXT,phone TEXT,email TEXT,photo TEXT)',()))
def profile_data(owner):
 profile_init();rows=analytics.sql(('SELECT * FROM user_profiles WHERE id=?',(owner,)))[0];w=rewards.wallet(owner)
 stats=analytics.sql(('SELECT edits FROM visitors WHERE id=?',(owner,)),("SELECT count(*) AS n FROM token_holds WHERE owner=? AND state='spent'",(owner,))); edits=stats[0][0]['edits'] if stats[0] else 0; spent=stats[1][0]['n']
 return dict(rows[0] if rows else dict(id=owner,name='',phone='',email='',photo=''),balance=w['balance'],referrals=w['referrals'],edits=edits,spent=spent,editing=next((j['state'] for j in jobs.values() if j.get('owner')==owner and j['state'] in ('queued','running','uploading')),'idle'))
@app.route('/api/profile',methods=['GET','POST'])
def public_profile():
 owner=owner_id()
 if not owner:return '',401
 profile_init()
 if request.method=='POST':
  d=request.get_json() or {};name=str(d.get('name',''))[:100];phone=str(d.get('phone',''))[:30];email=str(d.get('email',''))[:150];photo=str(d.get('photo',''))
  if photo and (len(photo)>180000 or not re.fullmatch(r'data:image/(?:jpeg|png|webp);base64,[A-Za-z0-9+/=]+',photo)):return jsonify(error='Invalid photo'),400
  analytics.sql(('INSERT INTO user_profiles VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,phone=excluded.phone,email=excluded.email,photo=excluded.photo',(owner,name,phone,email,photo)))
 return jsonify(profile_data(owner))
@app.get('/api/admin/profile')
def admin_profile():
 if not worker():return '',403
 owner=request.args.get('id','');rewards.init()
 if not analytics.sql(('SELECT id FROM wallets WHERE id=?',(owner,)))[0]:return jsonify(error='ID not found'),404
 return jsonify(profile_data(owner))
