#!/bin/bash
# Modül testlerini ayrı bir veritabanında çalıştırır; demo verisine dokunmaz.
set -uo pipefail
cd "$(dirname "$0")/.."
DB=aero_quality_test
drop() { docker compose exec -T db dropdb -U odoo --if-exists --force "$DB"; }
docker compose up -d --wait db >/dev/null 2>&1
drop 2>/dev/null
log=$(mktemp)
docker compose run --rm -T odoo odoo -d "$DB" -i aero_quality --test-tags aero --stop-after-init --no-http >"$log" 2>&1
status=$?
grep -E " (ERROR|CRITICAL) |Error:|post-tests|error\(s\) of" "$log" | cut -c1-240
drop
# Hiç test çalışmadıysa başarılı sayma.
grep -qE "0 failed, 0 error\(s\) of [1-9][0-9]* tests" "$log" || status=1
rm -f "$log"
[ $status -eq 0 ] && echo "TÜM TESTLER GEÇTİ" || echo "TESTLER BAŞARISIZ"
exit $status
