import os, datetime, threading, requests, ipaddress
from functools import lru_cache
from firebase_admin import initialize_app, credentials, firestore
_db=None
_lock=threading.Lock()
def db():
 global _db
 with _lock:
  if _db is None:
   initialize_app(credentials.Certificate(os.environ.get('FIREBASE_CREDENTIALS','/etc/secrets/firebase.json')))
   _db=firestore.client()
 return _db
@lru_cache(maxsize=512)
def geo(ip):
 try:
  if not ipaddress.ip_address(ip).is_global: return {}
  r=requests.get('https://ipwho.is/'+ip,timeout=4).json()
  if r.get('success'): return {k:str(r.get(k,'Unknown'))[:80] for k in ('country','region','city')}
 except Exception: pass
 return {}
def visit(vid,ip,device):
 try:
  d=db(); ref=d.collection('visitors').document(vid); day=datetime.date.today().isoformat(); old=ref.get().to_dict() or {}
  if old.get('day')==day:return
  loc=geo(ip); batch=d.batch(); batch.set(ref,dict(loc,day=day,device=device,visits=firestore.Increment(1)),merge=True)
  batch.set(d.collection('website').document('stats'),{'visits':firestore.Increment(1),'unique':firestore.Increment(0 if old else 1)},merge=True)
  batch.commit()
 except Exception as e: print('Analytics:',type(e).__name__,flush=True)
def completed(vid,mode):
 try:
  d=db(); batch=d.batch(); batch.set(d.collection('website').document('stats'),{'edits':firestore.Increment(1),mode:firestore.Increment(1)},merge=True); batch.set(d.collection('visitors').document(vid),{'edits':firestore.Increment(1)},merge=True); batch.commit()
 except Exception as e: print('Analytics:',type(e).__name__,flush=True)
def notice():return db().collection('website').document('notice').get().to_dict() or {'enabled':False,'text':''}
def set_notice(data):db().collection('website').document('notice').set(data,merge=True)
def stats():
 d=db(); s=d.collection('website').document('stats').get().to_dict() or {}; rows=[]
 for x in d.collection('visitors').order_by('day',direction=firestore.Query.DESCENDING).limit(20).stream():
  v=x.to_dict(); rows.append(dict(v,id=x.id[:10]))
 return dict(s,recent=rows)
