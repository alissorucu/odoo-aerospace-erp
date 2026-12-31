"""veri/ klasöründeki CSV'leri Odoo'ya yükler.

Her satırın sabit bir dış kimliği (id sütunu) vardır. Betik tekrar çalıştırıldığında
yeni kayıt açmaz, var olanı günceller.

`bugün-30` veya `bugün+45` biçimindeki hücreler yükleme gününe göre tarihe çevrilir.
Böylece demo hangi gün kurulursa kurulsun geçerli onay geçerli, süresi dolmak üzere
olan onay dolmak üzere kalır.
"""
import csv
import datetime
import pathlib
import re
import sys

from odoo_api import Odoo

DATA = pathlib.Path(__file__).resolve().parent.parent / "veri"
# Bu kayıtlar yalnızca bir kez yüklenir: kullanıcı parolasını değiştirmiş olabilir,
# onaylanmış kalibrasyon ise artık değiştirilemez.
LOAD_ONCE = ("res.users", "aero.calibration")
RELATIVE_DATE = re.compile(r"bugün([+-]\d+)?")


def resolve_dates(rows, today=None):
    today = today or datetime.date.today()
    for row in rows:
        for index, cell in enumerate(row):
            match = RELATIVE_DATE.fullmatch(cell)
            if match:
                days = int(match.group(1) or 0)
                row[index] = (today + datetime.timedelta(days=days)).isoformat()


def configure_warehouse(odoo):
    """İki adımlı mal kabul: önce karantina görevi gören Giriş konumu, sonra depo."""
    warehouse = odoo.search("stock.warehouse", [], limit=1)
    odoo.write("stock.warehouse", warehouse, reception_steps="two_steps")
    [row] = odoo.read("stock.warehouse", warehouse, ["wh_input_stock_loc_id"])
    odoo.write("stock.location", row["wh_input_stock_loc_id"][0], aero_quarantine=True)
    print("Depo: iki adımlı mal kabul, Giriş konumu karantina olarak işaretlendi")


def load_file(odoo, path):
    model = path.stem.split("_", 1)[1]
    with path.open(encoding="utf-8", newline="") as handle:
        header, *rows = list(csv.reader(handle))
    resolve_dates(rows)
    if model in LOAD_ONCE:
        known = odoo.call(
            "ir.model.data", "search_read", fields=["name"],
            domain=[["module", "=", "aero_demo"], ["model", "=", model]],
        )
        known = {f"aero_demo.{row['name']}" for row in known}
        rows = [row for row in rows if row[0] not in known]
        if not rows:
            print(f"{path.name}: kayıtlar zaten var")
            return
    result = odoo.call(model, "load", fields=header, data=rows)
    errors = [m for m in result["messages"] if m.get("type") == "error"]
    if errors or not result["ids"]:
        for message in result["messages"]:
            print(f"  satır {message.get('record', '?')}: {message.get('message')}", file=sys.stderr)
        raise SystemExit(f"{path.name} yüklenemedi, hiçbir satırı kaydedilmedi.")
    if model == "aero.calibration":
        odoo.call(model, "action_confirm", result["ids"])
    print(f"{path.name}: {len(result['ids'])} kayıt")


def main():
    odoo = Odoo()
    configure_warehouse(odoo)
    for path in sorted(DATA.glob("*.csv")):
        load_file(odoo, path)


if __name__ == "__main__":
    main()
