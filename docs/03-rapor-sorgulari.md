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
