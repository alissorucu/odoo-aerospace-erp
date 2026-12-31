# Muhasebe kurulmadan önce çalışmalıdır: hesap planı şirketin ülkesine göre seçilir.
installed = env["ir.module.module"].search([("state", "=", "installed")]).mapped("name")
assert "account" not in installed, "Muhasebe zaten kurulu, şirket ülkesi artık değiştirilemez."
env["res.lang"]._activate_lang("en_US")
env["res.lang"]._activate_lang("tr_TR")
currency = env.ref("base.TRY")
currency.active = True
env.ref("base.main_company").write(
    {
        "name": "Demo Havacılık ve Savunma A.Ş.",
        "country_id": env.ref("base.tr").id,
        "currency_id": currency.id,
    }
)
env.ref("base.user_admin").write({"lang": "tr_TR", "tz": "Europe/Istanbul"})
env.cr.commit()
