# Rapor Sorguları

Çalıştırma: `docker compose exec db psql -U odoo -d havacilik_demo`

Arayüzdeki karşılıkları: Havacılık Kalite > Kalite Analizi (Excel'e aktarılabilir) ve lot ekranındaki **Takıldığı Ürün**.

## Tedarikçi ret oranı

```sql
SELECT s.name AS tedarikci,
       count(*) AS lot,
       count(*) FILTER (WHERE i.state = 'failed') AS ret,
       round(100.0 * count(*) FILTER (WHERE i.state = 'failed') / count(*), 1) AS ret_orani
  FROM aero_inspection i
  JOIN res_partner s ON s.id = i.partner_id
 WHERE i.state IN ('passed', 'failed')
   AND i.inspection_type = 'incoming'
 GROUP BY s.name
 ORDER BY ret_orani DESC, lot DESC;
```

## Geri çağırma: bu lot hangi uçaklara girdi?

Hatalı hammadde lotundan başlar, alt montajlar üzerinden yukarı çıkar.

```sql
WITH RECURSIVE kullanim AS (
    SELECT l.id AS ust_lot_id, 0 AS seviye
      FROM stock_lot l
     WHERE l.name = 'PRP-2611-A'
    UNION
    SELECT uretilen.lot_id, k.seviye + 1
      FROM kullanim k
      JOIN stock_move_line tuketilen
        ON tuketilen.lot_id = k.ust_lot_id AND tuketilen.state = 'done'
      JOIN stock_move_line_consume_rel r ON r.produce_line_id = tuketilen.id
      JOIN stock_move_line uretilen ON uretilen.id = r.consume_line_id
)
SELECT DISTINCT k.seviye, p.default_code AS parca, u.name AS seri_no
  FROM kullanim k
  JOIN stock_lot u ON u.id = k.ust_lot_id
  JOIN product_product p ON p.id = u.product_id
 WHERE k.seviye > 0
 ORDER BY k.seviye, seri_no;
```

## Açık uygunsuzluklar ve bekleme süresi

```sql
SELECT n.name, n.severity, n.state, l.name AS lot,
       date_part('day', now() AT TIME ZONE 'utc' - n.create_date) AS gun
  FROM aero_nonconformance n
  JOIN stock_lot l ON l.id = n.lot_id
 WHERE n.state <> 'closed'
 ORDER BY n.create_date;
```

## Sapmış cihaz: hangi lotlar şüpheli?

Tolerans dışı bulunan her kalibrasyon için, önceki kalibrasyona dayanarak kabul edilmiş lotlar.

```sql
SELECT c.name AS kalibrasyon, e.serial_no AS cihaz, p.default_code AS parca, l.name AS lot,
       i.name AS kontrol, il.name AS olcum, il.measured_value AS deger, il.unit AS birim
  FROM aero_calibration c
  JOIN maintenance_equipment e ON e.id = c.equipment_id
  JOIN aero_inspection_line il ON il.calibration_id = c.previous_id
  JOIN aero_inspection i ON i.id = il.inspection_id AND i.state = 'passed'
  JOIN stock_lot l ON l.id = i.lot_id
  JOIN product_product p ON p.id = l.product_id
 WHERE c.state = 'confirmed'
   AND c.result <> 'pass'
 ORDER BY c.date DESC, i.inspection_date;
```

## Hangi seri numarası hangi revizyonla üretildi?

```sql
SELECT p.default_code AS urun, l.name AS seri_no, b.code AS revizyon,
       ec.name AS degisiklik, ec.decided_date::date AS onay_tarihi
  FROM mrp_production mo
  JOIN stock_move m ON m.production_id = mo.id AND m.product_id = mo.product_id AND m.state = 'done'
  JOIN stock_move_line ml ON ml.move_id = m.id
  JOIN stock_lot l ON l.id = ml.lot_id
  JOIN product_product p ON p.id = mo.product_id
  LEFT JOIN mrp_bom b ON b.id = mo.bom_id
  LEFT JOIN aero_engineering_change ec ON ec.new_bom_id = b.id AND ec.state = 'approved'
 ORDER BY urun, seri_no;
```
