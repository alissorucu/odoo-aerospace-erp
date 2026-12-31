"""Gösterge paneli ve raporlar için beş aylık kurgu geçmiş.

Her lot gerçek iş akışından geçer (sipariş, kabul, kontrol, karar, yedek parça sevkiyatı),
sonra kayıtların tarihi geriye alınır. Bir kez çalışır.
"""
from collections import defaultdict
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.fields import Command

MARKER = "DEMO-GECMIS"
RETURNED = ("return", "Tedarikçi proses parametresi sınır dışına kaymış.", "Tedarikçiden 8D raporu istendi.")
SCRAPPED = ("scrap", "Taşıma sırasında darbe almış, ölçü bozulmuş.", "Ambalaj şartnamesi güncellendi.")
# kaç ay önce, gün, tedarikçi, ürün, lot ön eki, miktar, sınır dışı ölçüm, karar
LOTS = [
    (5, 6, "ted_kompozit", "urun_prepreg", "PRP", 12, None, None),
    (5, 9, "ted_aviyonik", "urun_servo", "SRV", 4, None, None),
    (5, 21, "ted_mekanik", "urun_pervane", "PRV", 1, None, None),
    (4, 4, "ted_kompozit", "urun_prepreg", "PRP", 12, {"Reçine oranı": 38.2}, RETURNED),
    (4, 5, "ted_kompozit", "urun_petek", "PTK", 6, None, None),
    (4, 14, "ted_aviyonik", "urun_servo", "SRV", 4, None, None),
    (4, 19, "ted_mekanik", "urun_inis", "INS", 1, None, None),
    (3, 3, "ted_kompozit", "urun_prepreg", "PRP", 12, None, None),
    (3, 8, "ted_mekanik", "urun_inis", "INS", 1, {"Kritik ölçü sapması": 0.07}, SCRAPPED),
    (3, 11, "ted_mekanik", "urun_pervane", "PRV", 1, None, None),
    (3, 17, "ted_aviyonik", "urun_servo", "SRV", 8, None, None),
    (2, 2, "ted_kompozit", "urun_prepreg", "PRP", 24, {"Alan ağırlığı": 214}, RETURNED),
    (2, 6, "ted_kompozit", "urun_petek", "PTK", 6, None, None),
    (2, 12, "ted_aviyonik", "urun_servo", "SRV", 4, None, None),
    (2, 16, "ted_mekanik", "urun_pervane", "PRV", 2, None, None),
    (2, 20, "ted_mekanik", "urun_inis", "INS", 1, None, None),
    (1, 3, "ted_kompozit", "urun_prepreg", "PRP", 24, None, None),
    (1, 5, "ted_kompozit", "urun_petek", "PTK", 12, None, None),
    (1, 10, "ted_aviyonik", "urun_servo", "SRV", 8, None, None),
    (1, 13, "ted_mekanik", "urun_inis", "INS", 1, None, None),
]

env = env(user=env.ref("base.user_admin"), context={"lang": "tr_TR", "tz": "Europe/Istanbul"})  # noqa: F821
ref = lambda name: env.ref(f"aero_demo.{name}")
inspector, manager = ref("kul_kalite"), ref("kul_kalite_yonetici")
dates = defaultdict(list)  # kayıtlar -> geriye alınacak tarih


def ship(picking, lot, quantity):
    """Transferi yalnızca bu lotla tamamlar."""
    move = picking.move_ids
    move.move_line_ids.unlink()
    lot_vals = {"lot_id": lot.id} if isinstance(lot, type(env["stock.lot"])) else {"lot_name": lot}
    move.move_line_ids = [
        Command.create(
            {
                "picking_id": picking.id,
                "product_id": move.product_id.id,
                "quantity": quantity,
                "location_id": move.location_id.id,
                "location_dest_id": move.location_dest_id.id,
                **lot_vals,
            }
        )
    ]
    move.picked = True
    picking.button_validate()
    assert picking.state == "done", picking.name


def run(day, vendor, product, lot_name, quantity, wrong, decision):
    order = env["purchase.order"].create(
        {
            "partner_id": vendor.id,
            "origin": MARKER,
            "order_line": [
                Command.create(
                    {"product_id": product.id, "product_qty": quantity, "price_unit": product.standard_price}
                )
            ],
        }
    )
    order.button_confirm()
    receipt = order.picking_ids
    ship(receipt, lot_name, quantity)
    dates[day - timedelta(days=12)].append(order)
    dates[day].append(receipt)

    inspection = receipt.aero_inspection_ids.with_user(inspector)
    inspection.coc_number = f"COC-{lot_name}"
    for line in inspection.line_ids:
        if line.check_type == "visual":
            line.visual_result = "ok"
        else:
            value = (wrong or {}).get(line.name, (line.value_min + line.value_max) / 2)
            line.write({"measured_value": value, "is_measured": True})
    lot = inspection.lot_id.with_env(env)
    dates[day + timedelta(days=1)] += [inspection, lot]
    if wrong:
        inspection.action_fail()
        ncr = inspection.nonconformance_ids.with_user(manager)
        ncr.action_review()
        ncr.write(dict(zip(("disposition", "root_cause", "corrective_action"), decision)))
        ncr.action_close()
        dates[day + timedelta(days=4)].append(ncr)
        if ncr.return_picking_id:
            ship(ncr.return_picking_id.with_env(env), lot, quantity)
            dates[day + timedelta(days=6)].append(ncr.return_picking_id)
        return
    inspection.action_pass()
    putaway = receipt.move_ids.move_dest_ids.picking_id
    ship(putaway, lot, quantity)
    dates[day + timedelta(days=2)].append(putaway)
    sale = env["sale.order"].create(
        {
            "partner_id": ref("mus_kurum").id,
            "client_order_ref": f"{MARKER}-YEDEK",
            "order_line": [
                Command.create(
                    {
                        "product_id": product.id,
                        "product_uom_qty": quantity,
                        "price_unit": product.standard_price * 1.25,
                    }
                )
            ],
        }
    )
    sale.action_confirm()
    ship(sale.picking_ids, lot, quantity)
    dates[day + timedelta(days=7)] += [sale, sale.picking_ids]


COLUMNS = {
    "purchase.order": ("date_order", "date_approve"),
    "sale.order": ("date_order",),
    "stock.picking": ("scheduled_date", "date_done"),
    "stock.move": ("date",),
    "stock.move.line": ("date",),
    "aero.inspection": ("inspection_date",),
    "aero.nonconformance": ("closed_date",),
}


def backdate(record, when):
    columns = ("create_date", *COLUMNS.get(record._name, ()))
    sets = ", ".join(f"{column} = %s" for column in columns)
    env.cr.execute(
        f"UPDATE {record._table} SET {sets} WHERE id IN %s", [*[when] * len(columns), tuple(record.ids)]
    )
    env.cr.execute(
        "UPDATE mail_message SET date = %s, create_date = %s WHERE model = %s AND res_id IN %s",
        [when, when, record._name, tuple(record.ids)],
    )
    if record._name == "stock.picking":
        backdate(record.move_ids, when)
        backdate(record.move_ids.move_line_ids, when)


if env["purchase.order"].search_count([("origin", "=", MARKER)], limit=1):
    print("Geçmiş zaten yüklü.")
else:
    now = fields.Datetime.now().replace(hour=8, minute=0, second=0)
    for index, (months, day, vendor, product, prefix, *rest) in enumerate(LOTS, 1):
        when = now - relativedelta(months=months) + relativedelta(day=day)
        run(when, ref(vendor), ref(product), f"{prefix}-{when:%y%m}-S{index:02d}", *rest)
    env.flush_all()
    for when, records in dates.items():
        for record in records:
            backdate(record, when)
    env.cr.commit()
    print(f"{len(LOTS)} lotluk geçmiş yüklendi.")
