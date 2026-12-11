import analytics,re,json
DEFAULT={'price':5,'upi':'','whatsapp':'','prompts':['']*5,'enabled':False}
def init():
 analytics.sql(('CREATE TABLE IF NOT EXISTS premium_settings(id INTEGER PRIMARY KEY,data TEXT)',()),('CREATE TABLE IF NOT EXISTS premium_wallet(owner TEXT PRIMARY KEY,balance INTEGER NOT NULL CHECK(balance>=0))',()),('CREATE TABLE IF NOT EXISTS premium_holds(job TEXT PRIMARY KEY,owner TEXT,amount INTEGER,state TEXT)',()),('CREATE TABLE IF NOT EXISTS premium_ledger(ref TEXT PRIMARY KEY,owner TEXT,amount INTEGER)',()))
def settings():
 init(); rows=analytics.sql(('SELECT data FROM premium_settings WHERE id=1',()))[0];return dict(DEFAULT,**(json.loads(rows[0]['data']) if rows else {}))
def save(d):
 s=settings();s.update({k:v for k,v in d.items() if k in DEFAULT});s['price']=int(s['price']);s['enabled']=bool(s['enabled']);s['whatsapp']=str(s['whatsapp']).strip().lstrip('+');s['upi']=str(s['upi']).strip()
 if not 1<=s['price']<=100000 or not isinstance(s['prompts'],list) or len(s['prompts'])!=5 or any(not isinstance(p,str) or len(p)>12000 for p in s['prompts']):raise ValueError('Invalid settings')
 if s['enabled'] and (not re.fullmatch(r'[\w.\-]+@[\w.\-]+',s['upi']) or not re.fullmatch(r'[1-9]\d{9,14}',s['whatsapp']) or not all(p.strip() for p in s['prompts'])):raise ValueError('UPI, WhatsApp and five prompts required')
 analytics.sql(('INSERT INTO premium_settings VALUES(1,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data',(json.dumps(s),)));return s
def balance(owner):
 init();r=analytics.sql(('SELECT balance FROM premium_wallet WHERE owner=?',(owner,)))[0];return r[0]['balance'] if r else 0
def adjust(owner,amount,ref):
 init();amount=int(amount)
 if not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}',owner) or not amount or abs(amount)>1000000 or not ref.strip():raise ValueError('Invalid wallet, amount or reference')
 analytics.sql(('BEGIN IMMEDIATE',()),('INSERT OR IGNORE INTO premium_wallet VALUES(?,0)',(owner,)),('INSERT INTO premium_ledger SELECT ?,?,? WHERE (SELECT balance FROM premium_wallet WHERE owner=?)+?>=0',(ref,owner,amount,owner,amount)),('UPDATE premium_wallet SET balance=balance+? WHERE owner=? AND changes()=1',(amount,owner)),('COMMIT',()));return balance(owner)
def reserve(owner,job,amount):
 init();analytics.sql(('BEGIN IMMEDIATE',()),("INSERT INTO premium_holds SELECT ?,owner,?,'held' FROM premium_wallet WHERE owner=? AND balance>=?",(job,amount,owner,amount)),('UPDATE premium_wallet SET balance=balance-? WHERE owner=? AND changes()=1',(amount,owner)),('COMMIT',()));return bool(analytics.sql(('SELECT job FROM premium_holds WHERE job=?',(job,)))[0])
def settle(job,success):
 init();analytics.sql(('BEGIN IMMEDIATE',()),("UPDATE premium_wallet SET balance=balance+(SELECT amount FROM premium_holds WHERE job=?) WHERE owner=(SELECT owner FROM premium_holds WHERE job=? AND state='held') AND ?=0",(job,job,int(success))),("UPDATE premium_holds SET state=? WHERE job=? AND state='held'",('spent' if success else 'refunded',job)),('COMMIT',()))
