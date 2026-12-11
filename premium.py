import analytics,json,re
D={'enabled':0,'price':5,'upi':'','whatsapp':'','prompts':['']*5}
def init():
 analytics.sql(('CREATE TABLE IF NOT EXISTS premium_config(id INTEGER PRIMARY KEY,data TEXT)',()),('CREATE TABLE IF NOT EXISTS premium_wallet(owner TEXT PRIMARY KEY,balance INTEGER NOT NULL)',()),('CREATE TABLE IF NOT EXISTS premium_hold(job TEXT PRIMARY KEY,owner TEXT,amount INTEGER,state TEXT)',()),('CREATE TABLE IF NOT EXISTS premium_ledger(id TEXT PRIMARY KEY,owner TEXT,amount INTEGER)',()))
def config():
 init();r=analytics.sql(('SELECT data FROM premium_config WHERE id=1',()))[0];return {**D,**(json.loads(r[0]['data']) if r else {})}
def save(d):
 c={**config(),**{k:v for k,v in d.items() if k in D}}
 if type(c['price'])!=int or not 1<=c['price']<=100000 or c['enabled'] not in (0,1) or not isinstance(c['prompts'],list) or len(c['prompts'])!=5 or any(not isinstance(p,str) or len(p)>12000 for p in c['prompts']):raise ValueError('Invalid settings')
 if c['upi'] and not re.fullmatch(r'[\w.\-]+@[\w.\-]+',c['upi']):raise ValueError('Invalid UPI')
 if c['whatsapp'] and not re.fullmatch(r'[1-9][0-9]{9,14}',c['whatsapp']):raise ValueError('Invalid WhatsApp country code')
 if c['enabled'] and (not all(p.strip() for p in c['prompts']) or not c['upi'] or not c['whatsapp']):raise ValueError('Complete all settings first')
 analytics.sql(('INSERT OR REPLACE INTO premium_config VALUES(1,?)',(json.dumps(c),)));return c
def balance(o):
 init();r=analytics.sql(('SELECT balance FROM premium_wallet WHERE owner=?',(o,)))[0];return r[0]['balance'] if r else 0
def adjust(o,n,ref):
 init();
 if not re.fullmatch(r'[\w-]{1,100}',o) or type(n)!=int or not 0<abs(n)<=1000000 or not re.fullmatch(r'[\w-]{4,100}',ref):raise ValueError('Invalid ID, amount or reference')
 r=analytics.sql(('BEGIN IMMEDIATE',()),('INSERT OR IGNORE INTO premium_wallet VALUES(?,0)',(o,)),('INSERT OR IGNORE INTO premium_ledger SELECT ?,?,? WHERE (SELECT balance FROM premium_wallet WHERE owner=?)+?>=0',(ref,o,n,o,n)),('UPDATE premium_wallet SET balance=balance+? WHERE owner=? AND changes()=1 RETURNING balance',(n,o)),('COMMIT',()))
 if not r[3]:raise ValueError('Duplicate reference or insufficient balance')
 return r[3][0]['balance']
def reserve(o,j,n):
 r=analytics.sql(('BEGIN IMMEDIATE',()),("INSERT OR IGNORE INTO premium_hold SELECT ?,owner,?,'held' FROM premium_wallet WHERE owner=? AND balance>=?",(j,n,o,n)),('UPDATE premium_wallet SET balance=balance-? WHERE owner=? AND changes()=1',(n,o)),('COMMIT',()));return bool(analytics.sql(('SELECT job FROM premium_hold WHERE job=?',(j,)))[0])
def settle(j,ok):
 if ok:analytics.sql(("UPDATE premium_hold SET state='spent' WHERE job=? AND state='held'",(j,)));return
 analytics.sql(('BEGIN IMMEDIATE',()),("UPDATE premium_wallet SET balance=balance+(SELECT amount FROM premium_hold WHERE job=?) WHERE owner=(SELECT owner FROM premium_hold WHERE job=? AND state='held')",(j,j)),("UPDATE premium_hold SET state='refunded' WHERE job=? AND state='held'",(j,)),('COMMIT',()))
