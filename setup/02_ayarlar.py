import base64

env["res.config.settings"].create(
    {
        "group_stock_production_lot": True,
        "group_stock_multi_locations": True,
        "group_stock_adv_location": True,
        "group_mrp_routings": True,
        "group_uom": True,
    }
).execute()
# PDF'lerdeki "Your logo" yer tutucusunun yerine geçer.
with open("/mnt/extra-addons/aero_quality/static/description/icon.png", "rb") as icon:
    env.ref("base.main_company").logo = base64.b64encode(icon.read())
env.cr.commit()
