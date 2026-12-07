import os,time,hmac,hashlib,json,secrets,threading
from urllib.parse import parse_qsl
from flask import Flask,request,jsonify,send_file,make_response
import requests,io
import analytics
from flask import g
ADMIN=int(os.environ["ADMIN_CHAT_IDS"].split(",")[0])

app=Flask(__name__); app.config['MAX_CONTENT_LENGTH']=12*1024*1024
TOKEN=os.environ['TELEGRAM_TOKEN']; KEY=os.environ['WORKER_KEY']; jobs={}; lock=threading.Lock()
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
def worker():return hmac.compare_digest(request.headers.get('X-Worker-Key',''),KEY)
def api(method,**kw):
 r=requests.post(f'https://api.telegram.org/bot{TOKEN}/{method}',timeout=45,**kw); r.raise_for_status(); return r.json()['result']
@app.get('/')
def home():return send_file('index.html')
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
 threading.Thread(target=analytics.visit,args=(v,ip,device),daemon=True).start();return r
@app.get('/api/notice')
def notice():
 try:return jsonify(analytics.notice())
 except Exception:return jsonify(enabled=False,text=''),503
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
@app.post('/api/worker-status')
def heartbeat():
 if not worker():return '',403
 d=request.json or {}
 with lock:worker_status.update(seen=time.time(),busy=bool(d.get('busy')),started=float(d.get('started',0)),est=int(d.get('est',60)),mode=str(d.get('mode',''))[:60])
 return jsonify(ok=True)
@app.get('/api/busy')
def busy_status():
 with lock:
  w=dict(worker_status); pending=[j for j in jobs.values() if j['state'] in ('queued','running','uploading') and j['mode']!='action']; running=next((j for j in pending if j['state']=='running'),None)
 online=time.time()-w['seen']<25
 elapsed=max(0,int(time.time()-w.get('started',time.time()))) if w.get('busy') else 0
 return jsonify(online=online,busy=bool(pending or (online and w['busy'])),elapsed=elapsed,est=w.get('est',60),mode=w.get('mode',''),pct=running['pct'] if running else None,queued=len(pending))
@app.post('/api/jobs')
def create():
 uid=user(); vid=visitor(); owner=str(uid) if uid else vid; mode=request.form.get('mode'); f=request.files.get('photo')
 if not owner:return jsonify(error='Reload website'),401
  
 if not uid and mode=='edit_premium':return jsonify(error='Premium requires Telegram'),400
 uid=uid or ADMIN
 if mode not in ('edit_1','edit_2','edit_premium') or not f:return jsonify(error='Invalid photo/mode'),400
 with lock:
  for k in list(jobs):
   if time.time()-jobs[k]['created']>86400:del jobs[k]
  if mode in ('edit_1','edit_2') and (time.time()-worker_status['seen']>=25 or worker_status['busy'] or any(j['state'] in ('queued','running','uploading') and j['mode']!='action' for j in jobs.values())):return jsonify(error='Server busy or offline; please wait'),409
  if len([j for j in jobs.values() if j['state'] in ('queued','running','uploading')])>=20:return jsonify(error='Queue full'),429
  if any(j.get('owner')==owner and j['state'] in ('queued','running','uploading') for j in jobs.values()):return jsonify(error='Previous job pending'),409
  jid=secrets.token_urlsafe(18); jobs[jid]=dict(uid=uid,owner=owner,vid=vid,mode=mode,state='uploading',pct=0,created=time.time())
 try:
  msg=api('sendPhoto',data={'chat_id':uid,'caption':'Mini App: '+mode},files={'photo':(f.filename,f.stream,f.mimetype)})
  with lock:jobs[jid].update(state='queued',file_id=msg['photo'][-1]['file_id'],pct=5)
 except Exception:
  with lock:jobs[jid].update(state='failed')
  return jsonify(error='Telegram upload failed'),502
 return jsonify(id=jid)
@app.get('/api/jobs/<jid>')
def status(jid):
 uid=user(); owner=str(uid) if uid else visitor(); j=jobs.get(jid)
 if not owner or not j or j.get('owner')!=owner:return jsonify(error='Not found'),404
 return jsonify(state=j['state'],pct=j['pct'],message=j.get('message',''))
@app.get('/api/jobs/<jid>/image')
def result(jid):
 uid=user(); owner=str(uid) if uid else visitor(); j=jobs.get(jid)
 if not owner or not j or j.get('owner')!=owner or not j.get('result'):return '',404
 p=api('getFile',json={'file_id':j['result']})['file_path']; r=requests.get(f'https://api.telegram.org/file/bot{TOKEN}/{p}',timeout=45);r.raise_for_status();return send_file(io.BytesIO(r.content),mimetype='image/jpeg',download_name='edited.jpg')
@app.post('/api/claim')
def claim():
 if not worker():return '',403
 with lock:
  for jid,j in jobs.items():
   if j['state']=='queued':j.update(state='running',pct=8);return jsonify(id=jid,**j)
 return jsonify({})
@app.post('/api/update/<jid>')
def update(jid):
 if not worker():return '',403
 with lock:
  if jid not in jobs:return '',404
  j=jobs[jid]; was=j['state']; jobs[jid].update({k:v for k,v in request.json.items() if k in ('state','pct','result','message')})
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
