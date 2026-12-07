import os, json, time, hashlib, threading
from flask import request, jsonify, send_file
from google.cloud import firestore
import firebase_admin
from firebase_admin import credentials, messaging

_guard=threading.Lock()
_db=None

def db():
 global _db
 with _guard:
  if _db is None:
   if not firebase_admin._apps:
    firebase_admin.initialize_app(credentials.Certificate(os.environ.get('FIREBASE_CREDENTIALS','/etc/secrets/firebase.json')))
   _db=firestore.Client(project='mahakal-2d136', credentials=firebase_admin.get_app().credential.get_credential())
 return _db

def install(app, worker, api):
 @app.get('/firebase-messaging-sw.js')
 def sw():
  return send_file('firebase-messaging-sw.js',mimetype='application/javascript',max_age=0)
 @app.get('/api/notice')
 def notice():
  try:
   d=db().collection('settings').document('notice').get().to_dict() or {}
   return jsonify(enabled=bool(d.get('enabled')),text=d.get('text',''))
  except Exception:return jsonify(error='Notification storage unavailable'),503
 @app.post('/api/visit')
 def visit():
  d=request.get_json(silent=True) or {}; vid=str(d.get('id',''))
  if not 16<=len(vid)<=100:return '',400
  try:
   ref=db().collection('visitors').document(hashlib.sha256(vid.encode()).hexdigest())
   old=ref.get(); now=time.time()
   if old.exists and now-(old.to_dict().get('last',0))<86400:return jsonify(ok=True)
   ref.set({'last':now})
   for uid in os.environ.get('ADMIN_CHAT_IDS','').split(','):
    if uid.strip():
     try:api('sendMessage',json={'chat_id':int(uid),'text':'🌐 वेबसाइट पर नया/वापस आया विजिटर (24 घंटे में एक बार प्रति ब्राउज़र)।'})
     except Exception:pass
   return jsonify(ok=True)
  except Exception:return '',503
 @app.post('/api/subscribe')
 def subscribe():
  d=request.get_json(silent=True) or {}; token=d.get('token','')
  if not isinstance(token,str) or not 30<=len(token)<=4096:return '',400
  try:
   ref=db().collection('push_tokens').document(hashlib.sha256(token.encode()).hexdigest())
   if d.get('remove'):ref.delete()
   else:ref.set({'token':token,'updated':time.time()})
   return jsonify(ok=True)
  except Exception:return '',503
 @app.post('/api/admin/notice')
 def admin_notice():
  if not worker():return '',403
  d=request.get_json(silent=True) or {}; action=d.get('action'); text=str(d.get('text','')).strip()[:500]
  try:
   c=db(); ref=c.collection('settings').document('notice')
   if action=='alert':
    if not text:return '',400
    ref.set({'enabled':True,'text':text});return jsonify(ok=True)
   if action=='off':ref.set({'enabled':False},merge=True);return jsonify(ok=True)
   if action=='stats':return jsonify(visitors=c.collection('visitors').count().get()[0][0].value,subscribers=c.collection('push_tokens').count().get()[0][0].value)
   if action=='push' and text:
    sent=failed=0; batch=[]
    def deliver(docs):
     result=messaging.send_each_for_multicast(messaging.MulticastMessage(tokens=[x.to_dict()['token'] for x in docs],data={'title':'RTPS ONLINE SANDEEP','body':text}))
     for doc,r in zip(docs,result.responses):
      if isinstance(r.exception,messaging.UnregisteredError):doc.reference.delete()
     return result.success_count,result.failure_count
    for doc in c.collection('push_tokens').stream():
     batch.append(doc)
     if len(batch)==500:
      a,b=deliver(batch);sent+=a;failed+=b;batch=[]
    if batch:
     a,b=deliver(batch);sent+=a;failed+=b
    return jsonify(sent=sent,failed=failed)
   return '',400
  except Exception as e:
   app.logger.warning('Notification operation failed: %s',type(e).__name__);return jsonify(error='Firebase setup or delivery failed'),503
