"""Kalibrasyon ve mühendislik değişikliği için sunumda gösterilecek açık işler.

1. Multimetreyle kabul edilen bir servo lotu kanada takılır. Laboratuvar multimetreyi sapmış
   bulur, kalibrasyon kaydı onay bekler: onaylayan kişi şüpheli lotları ve ürünleri görür.
2. Kanadın yeni revizyonu kalite yöneticisinin onayını, açık bir üretim emri de bu kararı bekler.

Bir kez çalışır. Hata olursa hiçbir şey kaydedilmez.
"""
from odoo import fields
from odoo.fields import Command

CERTIFICATE = "DEMO-KAL-4103"
SERVO_LOT, WING_SERIAL = "SRV-2612-A", "KNT-0003"

env = env(user=env.ref("base.user_admin"), context={"lang": "tr_TR", "tz": "Europe/Istanbul"})  # noqa: F821
ref = lambda name: env.ref(f"aero_demo.{name}")


def receive_servos():
    servo = ref("urun_servo")
    order = env["purchase.order"].create(
        {
            "partner_id": ref("ted_aviyonik").id,
            "order_line": [
                Command.create({"product_id": servo.id, "product_qty": 8, "price_unit": 38000})
            ],
        }
    )
    order.button_confirm()
    receipt = order.picking_ids
    move = receipt.move_ids
    move.move_line_ids.unlink()
    move.move_line_ids = [
        Command.create(
            {
                "picking_id": receipt.id,
                "product_id": servo.id,
                "lot_name": SERVO_LOT,
                "quantity": 8,
                "location_id": move.location_id.id,
                "location_dest_id": move.location_dest_id.id,
            }
        )
    ]
    validate(receipt)
    inspection = receipt.aero_inspection_ids.with_user(ref("kul_kalite"))
    inspection.coc_number = "COC-AVY-91"
    for line in inspection.line_ids:
        if line.check_type == "visual":
            line.visual_result = "ok"
        else:
            line.write({"measured_value": 27.2, "is_measured": True})
    inspection.action_pass()
    validate(receipt.move_ids.move_dest_ids.picking_id)
    return inspection.lot_id.with_env(env)


def validate(picking):
    picking.move_ids.picked = True
    picking.button_validate()
    assert picking.state == "done", picking.name


def wing_order():
    order = env["mrp.production"].create(
        {"product_id": ref("urun_kanat").id, "product_qty": 1, "bom_id": ref("agac_kanat").id}
    )
    order.action_confirm()
    return order


def build_wing(servos):
    order = wing_order()
    order.action_assign()
    order.lot_producing_ids = env["stock.lot"].create(
        {"name": WING_SERIAL, "product_id": order.product_id.id}
    )
    order.qty_producing = 1
    order.set_qty_producing()
    move = order.move_raw_ids.filtered(lambda m: m.product_id == servos.product_id)
    move.move_line_ids.lot_id = servos
    order.move_raw_ids.picked = True
    order.button_mark_done()
    assert order.state == "done", order.name


def draft_calibration():
    env["aero.calibration"].with_user(ref("kul_kalite")).create(
        {
            "equipment_id": ref("cihaz_multimetre").id,
            "date": fields.Date.context_today(env.user),
            "date_due": fields.Date.add(fields.Date.context_today(env.user), years=1),
            "result": "adjusted",
            "deviation": "24-30 V aralığında 0,6 V düşük okuyor. Ayarlandı, ayar sonrası sapma 0,02 V.",
            "certificate_number": CERTIFICATE,
            "partner_id": ref("lab_kalibrasyon").id,
        }
    )


def submit_change():
    change = env["aero.engineering.change"].with_user(ref("kul_muhendis")).create(
        {
            "title": "Kanat kök bağlantısının güçlendirilmesi",
            "bom_id": ref("agac_kanat").id,
            "reason": "improvement",
            "open_order_policy": "update",
            "description": "Statik test sonrası kök bağlantısında emniyet payı artırılıyor: "
            "cıvata sayısı 24'ten 28'e, petek çekirdek 4 m²'den 4,5 m²'ye çıkıyor.",
        }
    )
    change.action_create_revision()
    for line in change.new_bom_id.bom_line_ids:
        if line.product_id == ref("urun_civata"):
            line.product_qty = 28
        elif line.product_id == ref("urun_petek"):
            line.product_qty = 4.5
    change.action_submit()
    return change


if env["aero.calibration"].search_count([("certificate_number", "=", CERTIFICATE)], limit=1):
    print("Açık işler zaten yüklü.")
else:
    build_wing(receive_servos())
    draft_calibration()
    order = wing_order()
    change = submit_change()
    env.cr.commit()
    print(f"- {SERVO_LOT} kabul edildi, {WING_SERIAL} içinde kullanıldı")
    print("- MLT-01 multimetresinin kalibrasyonu onay bekliyor (sapma bulundu)")
    print(f"- {change.name} onay bekliyor, {order.name} bu kararı bekliyor")
