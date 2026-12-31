"""Demo veritabanını yaşayan bir şirkete çevirir.

1. uçak baştan sona üretilir (satış, satınalma, giriş kontrol, NCR, üretim, As-Built).
2. uçak bilerek yarım bırakılır; canlı sunumda gösterilecek açık işler burada oluşur.
"""
from odoo_api import Odoo, OdooError

MARKER = "DEMO-SOZLESME-001"
odoo = Odoo()


def product(name):
    return odoo.ref(f"aero_demo.{name}")


def step(text):
    print(f"- {text}")


def sale(reference, quantity=1):
    order = odoo.create(
        "sale.order",
        partner_id=odoo.ref("aero_demo.mus_kurum"),
        client_order_ref=reference,
        order_line=[[0, 0, {"product_id": product("urun_dh100"), "product_uom_qty": quantity}]],
    )
    odoo.call("sale.order", "action_confirm", order)
    return order


def purchase(vendor, lines, license_number=False, confirm=True):
    order = odoo.create(
        "purchase.order",
        partner_id=odoo.ref(f"aero_demo.{vendor}"),
        aero_export_license=license_number,
        order_line=[
            [0, 0, {"product_id": product(name), "product_qty": quantity, "price_unit": price}]
            for name, quantity, price in lines
        ],
    )
    if confirm:
        odoo.call("purchase.order", "button_confirm", order)
    return order


def receive(order, lots):
    """Siparişi teslim alır. lots: {ürün: [(lot adı, miktar), ...]}"""
    [data] = odoo.read("purchase.order", order, ["picking_ids"])
    [picking] = data["picking_ids"]
    moves = odoo.call(
        "stock.move", "search_read", domain=[["picking_id", "=", picking]],
        fields=["product_id", "location_id", "location_dest_id"],
    )
    by_product = {product(name): values for name, values in lots.items()}
    for move in moves:
        odoo.write(
            "stock.move", move["id"],
            move_line_ids=[[5, 0, 0]] + [
                [0, 0, {
                    "picking_id": picking,
                    "product_id": move["product_id"][0],
                    "location_id": move["location_id"][0],
                    "location_dest_id": move["location_dest_id"][0],
                    "lot_name": lot,
                    "quantity": quantity,
                }]
                for lot, quantity in by_product[move["product_id"][0]]
            ],
        )
        odoo.write("stock.move", move["id"], picked=True)
    validate(picking)
    return picking


def validate(picking):
    result = odoo.call("stock.picking", "button_validate", picking)
    [data] = odoo.read("stock.picking", picking, ["name", "state"])
    if data["state"] != "done":
        raise OdooError(f"{data['name']} tamamlanamadı: {result}")


def inspections(picking):
    return odoo.search("aero.inspection", [["picking_id", "=", picking], ["state", "=", "draft"]])


def fill(inspection, coc, override=None):
    """Ölçümleri sınırların ortasına, override içindekileri verilen değere ayarlar."""
    lines = odoo.call(
        "aero.inspection.line", "search_read", domain=[["inspection_id", "=", inspection]],
        fields=["name", "check_type", "value_min", "value_max"],
    )
    for line in lines:
        if line["check_type"] == "measure":
            value = (override or {}).get(line["name"], (line["value_min"] + line["value_max"]) / 2)
            odoo.write("aero.inspection.line", line["id"], measured_value=value, is_measured=True)
        else:
            odoo.write("aero.inspection.line", line["id"], visual_result="ok")
    if coc:
        odoo.write("aero.inspection", inspection, coc_number=coc)


def pass_all(picking, prefix):
    for index, inspection in enumerate(inspections(picking), 1):
        fill(inspection, f"COC-{prefix}-{index:02d}")
        odoo.call("aero.inspection", "action_pass", inspection)


def fail(inspection, override, coc):
    fill(inspection, coc, override)
    odoo.call("aero.inspection", "action_fail", inspection)
    [ncr] = odoo.search("aero.nonconformance", [["inspection_id", "=", inspection]])
    return ncr


def close_ncr(ncr, disposition, cause, action):
    odoo.call("aero.nonconformance", "action_review", ncr)
    odoo.write(
        "aero.nonconformance", ncr,
        disposition=disposition, root_cause=cause, corrective_action=action,
    )
    odoo.call("aero.nonconformance", "action_close", ncr)


def ship_return(ncr):
    [data] = odoo.read("aero.nonconformance", ncr, ["return_picking_id"])
    picking = data["return_picking_id"][0]
    odoo.write("stock.move", odoo.search("stock.move", [["picking_id", "=", picking]]), picked=True)
    validate(picking)


def put_away(receipt):
    """Giriş konumundaki malı depoya taşır."""
    moves = odoo.search("stock.move", [["move_orig_ids.picking_id", "=", receipt]])
    rows = odoo.read("stock.move", moves, ["picking_id"])
    for picking in {row["picking_id"][0] for row in rows}:
        picking_moves = odoo.search("stock.move", [["picking_id", "=", picking]])
        odoo.write("stock.move", picking_moves, picked=True)
        validate(picking)


def produce(name, bom, serial):
    order = odoo.create(
        "mrp.production", product_id=product(name), product_qty=1, bom_id=odoo.ref(f"aero_demo.{bom}")
    )
    odoo.call("mrp.production", "action_confirm", order)
    odoo.call("mrp.production", "action_assign", order)
    lot = odoo.create("stock.lot", name=serial, product_id=product(name))
    odoo.write("mrp.production", order, lot_producing_ids=[[6, 0, [lot]]], qty_producing=1)
    odoo.call("mrp.production", "set_qty_producing", order)
    raw = odoo.search("stock.move", [["raw_material_production_id", "=", order]])
    odoo.write("stock.move", raw, picked=True)
    result = odoo.call("mrp.production", "button_mark_done", order)
    [data] = odoo.read("mrp.production", order, ["name", "state"])
    if data["state"] != "done":
        raise OdooError(f"{data['name']} tamamlanamadı: {result}")
    return lot


def first_aircraft():
    print("1. uçak: baştan sona")
    sale(MARKER)
    step("Satış siparişi onaylandı")

    receipt = receive(
        purchase("ted_kompozit", [("urun_prepreg", 40, 4200), ("urun_petek", 20, 2600), ("urun_epoksi", 10, 1800)]),
        {"urun_prepreg": [("PRP-2611-A", 40)], "urun_petek": [("PTK-2611-A", 20)], "urun_epoksi": [("EPX-2611-A", 10)]},
    )
    pass_all(receipt, "KMP")
    put_away(receipt)
    step("Kompozit malzeme kabul edildi, kontrolden geçti, depoya alındı")

    rejected = receive(purchase("ted_kompozit", [("urun_prepreg", 20, 4200)]), {"urun_prepreg": [("PRP-2611-B", 20)]})
    ncr = fail(inspections(rejected)[0], {"Reçine oranı": 40.5}, "COC-KMP-90")
    close_ncr(
        ncr, "return", "Tedarikçinin emdirme hattında reçine dozajı kaymış.",
        "Tedarikçiden 8D raporu istendi, sonraki üç lotta tam kontrol uygulanacak.",
    )
    ship_return(ncr)
    step("İkinci prepreg lotu reddedildi, NCR kararıyla tedarikçiye iade edildi")

    receipt = receive(
        purchase("ted_aviyonik", [("urun_ukb", 1, 640000), ("urun_gnss", 1, 410000), ("urun_veribagi", 1, 350000)]),
        {"urun_ukb": [("UKB-0001", 1)], "urun_gnss": [("GNS-0001", 1)], "urun_veribagi": [("VBM-0001", 1)]},
    )
    pass_all(receipt, "AVY")
    put_away(receipt)

    receipt = receive(purchase("ted_aviyonik", [("urun_servo", 8, 38000)]), {"urun_servo": [("SRV-2611-A", 8)]})
    ncr = fail(inspections(receipt)[0], {"Besleme gerilimi": 26.8}, "COC-AVY-90")
    close_ncr(
        ncr, "use_as_is", "Test düzeneğinin kablo kaybı ölçümü düşük gösterdi.",
        "Servo çalışma aralığı 24-30 V. Sapma izniyle kullanıldı, düzenek kablosu değiştirildi.",
    )
    put_away(receipt)
    step("Aviyonikler kabul edildi, servo lotu sapma izniyle serbest bırakıldı")

    receipt = receive(
        purchase("ted_motor", [("urun_motor", 1, 1250000)], "DEMO-EUC-2026-014"), {"urun_motor": [("MTR-0001", 1)]}
    )
    pass_all(receipt, "ITK")
    put_away(receipt)
    receipt = receive(
        purchase("ted_mekanik", [("urun_pervane", 2, 72000), ("urun_inis", 1, 185000)]),
        {"urun_pervane": [("PRV-2611-A", 2)], "urun_inis": [("INS-2611-A", 1)]},
    )
    pass_all(receipt, "MEK")
    put_away(receipt)
    receipt = receive(purchase("ted_baglanti", [("urun_civata", 500, 85)]), {"urun_civata": [("CVT-2611-A", 500)]})
    put_away(receipt)
    step("Motor, mekanik parçalar ve bağlantı elemanları depoda")

    produce("urun_govde", "agac_govde", "GVD-0001")
    produce("urun_kanat", "agac_kanat", "KNT-0001")
    produce("urun_kanat", "agac_kanat", "KNT-0002")
    produce("urun_aviyonik", "agac_aviyonik", "AKT-0001")
    produce("urun_dh100", "agac_dh100", "DH100-0001")
    step("Alt montajlar ve DH100-0001 üretildi")


def final_acceptance():
    """DH100-0001 son kabulden geçmeden sevk edilemez."""
    [lot] = odoo.search("stock.lot", [["name", "=", "DH100-0001"], ["product_id", "=", product("urun_dh100")]])
    [data] = odoo.read("stock.lot", lot, ["aero_quality_state"])
    if data["aero_quality_state"] == "released":
        return
    if data["aero_quality_state"] == "none":
        odoo.call("stock.lot", "action_aero_request_inspection", lot)
    [inspection] = odoo.search("aero.inspection", [["lot_id", "=", lot], ["state", "=", "draft"]])
    fill(inspection, None, {"Boş ağırlık": 86.4, "Ağırlık merkezi sapması": 2.5, "Rölanti devri": 1480})
    odoo.call("aero.inspection", "action_pass", inspection)
    step("DH100-0001 son kabulden geçti, sevkiyata hazır")


def second_aircraft():
    print("2. uçak: sunumda gösterilecek açık işler")
    sale("DEMO-SOZLESME-002")
    receive(purchase("ted_kompozit", [("urun_prepreg", 30, 4200)]), {"urun_prepreg": [("PRP-2612-A", 30)]})
    step("PRP-2612-A karantinada, kontrol kaydı bekliyor")

    receipt = receive(purchase("ted_mekanik", [("urun_inis", 1, 185000)]), {"urun_inis": [("INS-2612-A", 1)]})
    ncr = fail(inspections(receipt)[0], {"Kritik ölçü sapması": 0.08}, "COC-MEK-91")
    odoo.call("aero.nonconformance", "action_review", ncr)
    step("INS-2612-A için NCR kurul kararı bekliyor")

    purchase("ted_dagitici", [("urun_ukb", 1, 590000)], confirm=False)
    step("Onaysız tedarikçiye uçuş kontrol bilgisayarı siparişi taslakta (onaylanınca engellenmeli)")
    purchase("ted_motor", [("urun_motor", 1, 1250000)], confirm=False)
    step("Belge numarası eksik motor siparişi taslakta (onaylanınca engellenmeli)")


def main():
    if odoo.search("sale.order", [["client_order_ref", "=", MARKER]], limit=1):
        print("Senaryo bu veritabanında zaten çalıştırılmış, tekrarlanmadı.")
    else:
        first_aircraft()
        second_aircraft()
    final_acceptance()


if __name__ == "__main__":
    main()
