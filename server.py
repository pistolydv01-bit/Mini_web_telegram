import os,time,hmac,hashlib,json,secrets,threading
from urllib.parse import parse_qsl
from flask import Flask,request,jsonify,send_file,make_response
import requests,io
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
@app.get('/api/session')
def session():
 uid=user()
 return jsonify(uid=uid),200 if uid else 401
@app.post('/api/jobs')
def create():
 uid=user(); mode=request.form.get('mode'); f=request.files.get('photo')
 if not uid:return jsonify(error='Telegram से Mini App खोलें'),401
 if mode not in ('edit_1','edit_2','edit_premium') or not f:return jsonify(error='Invalid photo/mode'),400
 with lock:
  for k in list(jobs):
   if time.time()-jobs[k]['created']>86400:del jobs[k]
  if any(j['uid']==uid and j['state'] in ('queued','running','uploading') for j in jobs.values()):return jsonify(error='Previous job pending'),409
  jid=secrets.token_urlsafe(18); jobs[jid]=dict(uid=uid,mode=mode,state='uploading',pct=0,created=time.time())
 try:
  msg=api('sendPhoto',data={'chat_id':uid,'caption':'Mini App: '+mode},files={'photo':(f.filename,f.stream,f.mimetype)})
  with lock:jobs[jid].update(state='queued',file_id=msg['photo'][-1]['file_id'],pct=5)
 except Exception:
  with lock:jobs[jid].update(state='failed')
  return jsonify(error='Telegram upload failed'),502
 return jsonify(id=jid)
@app.get('/api/jobs/<jid>')
def status(jid):
 uid=user(); j=jobs.get(jid)
 if not uid or not j or j['uid']!=uid:return jsonify(error='Not found'),404
 return jsonify(state=j['state'],pct=j['pct'],message=j.get('message',''))
@app.get('/api/jobs/<jid>/image')
def result(jid):
 uid=user(); j=jobs.get(jid)
 if not uid or not j or j['uid']!=uid or not j.get('result'):return '',404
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
  jobs[jid].update({k:v for k,v in request.json.items() if k in ('state','pct','result','message')})
 return jsonify(ok=True)
@app.post('/api/action')
def action():
 uid=user(); d=request.json or {}
 if not uid:return '',401
 if d.get('action') not in ('buy_plan','open_reviews'):return '',400
 with lock:
  jid=secrets.token_urlsafe(18);jobs[jid]=dict(uid=uid,mode='action',payload=d,state='queued',pct=0,created=time.time())
 return jsonify(ok=True)

from notifications import install
install(app, worker, api)
