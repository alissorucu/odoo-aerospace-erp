"""Odoo 19 JSON-2 API için küçük istemci. Yalnızca standart kütüphane kullanır."""
import json
import os
import urllib.error
import urllib.request


class OdooError(Exception):
    pass


class Odoo:
    def __init__(self, url=None, db=None, key=None):
        self.url = (url or os.environ.get("ODOO_URL", "http://127.0.0.1:8069")).rstrip("/")
        self.db = db or os.environ.get("ODOO_DB", "havacilik_demo")
        self.key = key or os.environ.get("ODOO_API_KEY")
        if not self.key:
            raise SystemExit("ODOO_API_KEY tanımlı değil. Bkz. README, 'API anahtarı' bölümü.")

    def call(self, model, method, ids=None, context=None, **params):
        body = dict(params)
        if ids is not None:
            body["ids"] = [ids] if isinstance(ids, int) else list(ids)
        body["context"] = {"lang": "tr_TR", "tz": "Europe/Istanbul", **(context or {})}
        request = urllib.request.Request(
            f"{self.url}/json/2/{model}/{method}",
            data=json.dumps(body).encode(),
            headers={
                "Authorization": f"bearer {self.key}",
                "Content-Type": "application/json",
                "X-Odoo-Database": self.db,
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            text = error.read().decode(errors="replace")
            try:
                text = json.loads(text).get("message", text)
            except ValueError:
                pass
            raise OdooError(f"{model}.{method}: {text}") from None

    def search(self, model, domain, **params):
        return self.call(model, "search", domain=domain, **params)

    def read(self, model, ids, fields):
        return self.call(model, "read", ids, fields=fields)

    def create(self, model, **vals):
        return self.call(model, "create", vals_list=[vals])[0]

    def write(self, model, ids, **vals):
        return self.call(model, "write", ids, vals=vals)

    def ref(self, xmlid):
        """'modul.ad' biçimindeki dış kimliğin kayıt numarasını döndürür."""
        module, name = xmlid.split(".", 1)
        rows = self.call(
            "ir.model.data", "search_read",
            domain=[["module", "=", module], ["name", "=", name]], fields=["res_id"],
        )
        if not rows:
            raise OdooError(f"{xmlid} bulunamadı. Önce veri_yukle.py çalıştırılmalı.")
        return rows[0]["res_id"]
