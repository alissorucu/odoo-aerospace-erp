from datetime import datetime, timedelta

keys = env(user=env.ref("base.user_admin"))["res.users.apikeys"]
key = keys._generate("rpc", "Demo betikleri", datetime.now() + timedelta(days=90))
env.cr.commit()
print("ODOO_API_KEY=" + key)
