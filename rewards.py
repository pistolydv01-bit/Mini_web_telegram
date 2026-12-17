import analytics

def init():
 analytics.sql(('CREATE TABLE IF NOT EXISTS reward_settings(k TEXT PRIMARY KEY,v INTEGER)',()),('CREATE TABLE IF NOT EXISTS wallets(id TEXT PRIMARY KEY, day TEXT, free INTEGER, bonus INTEGER DEFAULT 0, inviter TEXT, referrals INTEGER DEFAULT 0)',()),('CREATE TABLE IF NOT EXISTS token_holds(job TEXT PRIMARY KEY, owner TEXT, day TEXT, bucket TEXT, state TEXT)',()))
def settings():
 init();return dict({'enabled':1,'daily':2,'target':1,'reward':1},**{r['k']:r['v'] for r in analytics.sql(('SELECT * FROM reward_settings',()))[0] if r['k'] not in ('target','reward')})
def wallet(owner,ref=''):
 s=settings(); d=analytics.day(); ref=ref if ref!=owner else ''
 analytics.sql(('BEGIN IMMEDIATE',()),('INSERT OR IGNORE INTO wallets(id,day,free,inviter) VALUES(?,?,?,CASE WHEN EXISTS(SELECT 1 FROM wallets WHERE id=?) THEN ? ELSE NULL END)',(owner,d,s['daily'],ref,ref)),('UPDATE wallets SET referrals=referrals+1,bonus=bonus+CASE WHEN (referrals+1)%?=0 THEN ? ELSE 0 END WHERE id=(SELECT inviter FROM wallets WHERE id=?) AND changes()=1 AND ?=1',(s['target'],s['reward'],owner,s['enabled'])),('UPDATE wallets SET day=?,free=? WHERE id=? AND day<>?',(d,s['daily'],owner,d)),('COMMIT',()))
 w=analytics.sql(('SELECT * FROM wallets WHERE id=?',(owner,)))[0][0];return dict(s,**w,balance=w['free']+w['bonus'])
def reserve(owner,job):
 w=wallet(owner)
 if not w['enabled']:return True
 d=analytics.day()
 analytics.sql(('BEGIN IMMEDIATE',()),("INSERT OR IGNORE INTO token_holds SELECT ?,id,day,CASE WHEN free>0 THEN 'free' ELSE 'bonus' END,'held' FROM wallets WHERE id=? AND free+bonus>0",(job,owner)),("UPDATE wallets SET free=free-CASE WHEN (SELECT bucket FROM token_holds WHERE job=?)='free' THEN 1 ELSE 0 END,bonus=bonus-CASE WHEN (SELECT bucket FROM token_holds WHERE job=?)='bonus' THEN 1 ELSE 0 END WHERE id=? AND changes()=1",(job,job,owner)),('COMMIT',()))
 return bool(analytics.sql(('SELECT job FROM token_holds WHERE job=?',(job,)))[0])
def settle(job,success):
 init()
 if success:analytics.sql(("UPDATE token_holds SET state='spent' WHERE job=? AND state='held'",(job,)));return
 analytics.sql(('BEGIN IMMEDIATE',()),("UPDATE wallets SET free=free+CASE WHEN day=(SELECT day FROM token_holds WHERE job=?) AND (SELECT bucket FROM token_holds WHERE job=?)='free' THEN 1 ELSE 0 END,bonus=bonus+CASE WHEN (SELECT bucket FROM token_holds WHERE job=?)='bonus' THEN 1 ELSE 0 END WHERE id=(SELECT owner FROM token_holds WHERE job=? AND state='held')",(job,job,job,job)),("UPDATE token_holds SET state='refunded' WHERE job=? AND state='held'",(job,)),('COMMIT',()))
