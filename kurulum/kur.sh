#!/bin/bash
# Demoyu kurar. Tekrar çalıştırılabilir: var olan veritabanını silmez,
# modülü günceller ve ana veriyi tazeler.
set -euo pipefail
cd "$(dirname "$0")/.."
DB=havacilik_demo
ENV_FILE="${ENV_FILE:-.env}"
STANDARD="sale_management purchase stock mrp mrp_account purchase_stock sale_stock sale_mrp purchase_mrp account l10n_tr product_expiry maintenance project"

odoo_run() { docker compose run --rm -T odoo odoo "$@"; }
sql() { docker compose exec -T db psql -U odoo -d "$1" -tAc "$2"; }

echo "1/7 Veritabanı sunucusu"
docker compose up -d --wait db

if [ -z "$(sql postgres "select 1 from pg_database where datname='$DB'")" ]; then
  echo "2/7 Veritabanı, şirket ve standart modüller"
  odoo_run db init "$DB" --language tr_TR --country TR --username admin --password admin
  odoo_run shell -d "$DB" --no-http < kurulum/01_sirket.py
  # shellcheck disable=SC2086
  odoo_run module install -d "$DB" $STANDARD
else
  echo "2/7 $DB zaten var, korunuyor"
fi

echo "3/7 Havacılık kalite modülü"
if [ "$(sql "$DB" "select state from ir_module_module where name='aero_quality'")" = installed ]; then
  odoo_run module upgrade -d "$DB" aero_quality
else
  odoo_run module install -d "$DB" aero_quality
fi
odoo_run shell -d "$DB" --no-http < kurulum/02_ayarlar.py

echo "4/7 Odoo sunucusu"
docker compose up -d odoo
docker compose restart odoo
docker compose up -d --wait odoo

echo "5/7 API anahtarı ve ana veri"
if ! grep -qs '^ODOO_API_KEY=' "$ENV_FILE"; then
  key=$(odoo_run shell -d "$DB" --no-http < kurulum/03_api_anahtari.py 2>/dev/null | grep -o 'ODOO_API_KEY=.*')
  (umask 077; echo "$key" >> "$ENV_FILE")
fi
ODOO_API_KEY=$(sed -n 's/^ODOO_API_KEY=//p' "$ENV_FILE")
export ODOO_API_KEY ODOO_DB="$DB" ODOO_URL="http://127.0.0.1:${ODOO_PORT:-8069}" PYTHONDONTWRITEBYTECODE=1
python3 scripts/veri_yukle.py

echo "6/7 Beş aylık geçmiş ve örnek senaryo"
odoo_run shell -d "$DB" --no-http < kurulum/04_gecmis.py
python3 scripts/senaryo.py

echo "7/7 Sunumda gösterilecek açık işler"
odoo_run shell -d "$DB" --no-http < kurulum/05_acik_isler.py

echo "Hazır: $ODOO_URL (admin / admin, rol kullanıcıları: veri/04_res.users.csv)"
