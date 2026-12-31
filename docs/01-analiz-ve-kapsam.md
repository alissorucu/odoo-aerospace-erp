# Analiz ve Kapsam: Havacılık Üretimi için Odoo Demosu

Kurgu şirket: **Demo Havacılık ve Savunma A.Ş.** Ürün: **DH-100 Taktik İHA**.
Şirket, ürün, tedarikçi ve tutarların tamamı kurgudur. Gerçek bir firmanın verisi kullanılmamıştır.

## 1. Problem

Standart bir ERP kurulumu "parça geldi, stoğa girdi, üretimde kullanıldı" akışını yürütür.
Havacılık üretiminde bu yetmez. Şu sorulara da kayıtla cevap verilebilmelidir:

| Soru | Soran | Odoo Community'de durum |
|---|---|---|
| Bu parça onaylı bir tedarikçiden mi alındı? | Satınalma, denetçi | Yok |
| Kontrolü yapılmamış parça üretime girebilir mi? | Kalite | Engellenmiyor |
| Uygunsuz parçaya kim, hangi gerekçeyle karar verdi, parça nereye gitti? | Kalite, müşteri | Yok |
| 0007 seri nolu uçakta hangi lotlar var, plandan ne farkı var? | Saha destek, kaza inceleme | Kısmen (izlenebilirlik ekranı) |
| Hatalı çıkan lot hangi uçaklara girdi? | Kalite, saha destek | Kısmen |
| Ürünün yerli katkı oranı kabaca kaç? | Yönetim, teklif ekibi | Yok |

Odoo'nun Kalite ve PLM uygulamaları yalnızca Enterprise sürümündedir. Bu demo, eksik kalan
kalite katmanını Community üzerinde `aero_quality` modülüyle kurar.

## 2. Hedef süreç

```
Satış siparişi (1 adet DH-100)
  -> İhtiyaç planlama: çok seviyeli ürün ağacı, eksik malzemeler
  -> Satınalma      [KAPI 1: kritik parça yalnızca onaylı tedarikçiden]
  -> Mal kabul      -> lot otomatik KARANTİNA
  -> Giriş kontrol
        kabul       -> lot SERBEST -> depoya transfer
        ret         -> lot RET     -> NCR -> karar
                                       iade          -> tedarikçiye sevk belgesi
                                       hurda         -> stoktan düşülür
                                       yeniden işle  -> karantina, yeni kontrol
                                       sapma izni    -> serbest, As-Built'te görünür
  -> Üretim         [KAPI 2: yalnızca serbest ve raf ömrü dolmamış lot]
  -> Seri numaralı uçak -> KARANTİNA -> son kabul -> SERBEST
  -> Sevkiyat       [KAPI 3: son kabulü olmayan uçak çıkamaz] + As-Built kaydı
```

## 3. Gereksinimler ve testler

Testler `addons/aero_quality/tests` altındadır ve satınalma, depo, üretim, kalite personeli ve kalite
yöneticisi rollerindeki kullanıcılarla çalışır.

| No | Gereksinim | Kabul ölçütü | Test |
|---|---|---|---|
| R1 | Parça sınıfı | Ürün "Standart / Kritik / Uçuş Emniyeti Kritik" olarak işaretlenir | R2 testleri içinde |
| R2 | Onaylı tedarikçi | Onayı olmayan, askıda veya süresi dolmuş tedarikçiye kritik parça siparişi onaylanamaz. Satınalma nedeni taslakta görür, süresi dolacak onay hatırlatılır | `test_critical_part_needs_approved_supplier`, `test_buyer_is_warned_before_confirming`, `test_expired_or_suspended_approval_blocks`, `test_approval_scope`, `test_expiring_approval_is_reminded_once` |
| R3 | İhracat kontrolü | İşaretli parça, belge numarası girilmeden sipariş edilemez | `test_export_controlled_part_needs_document` |
| R4 | Kontrol | Kontrol zorunlu ürün teslim alınınca veya üretilince her lot için kontrol açılır | `test_receipt_opens_inspection`, `test_product_needs_final_acceptance_before_delivery`, `test_released_lot_can_be_inspected_again` |
| R5 | Kalite kapısı | Serbest olmayan veya raf ömrü dolan lot ayrılamaz, üretime ve müşteriye çıkamaz. Durum ve kabul sınırı elle değiştirilemez | `test_unchecked_lot_cannot_leave_quarantine`, `test_only_usable_lots_are_reserved`, `test_unreleased_lot_cannot_be_consumed`, `test_expired_lot_cannot_be_consumed`, `test_status_cannot_be_written_directly`, `test_inspector_cannot_change_criteria` |
| R6 | Uygunsuzluk (NCR) | Ret, NCR açar. Kararı kök nedenle birlikte yalnızca kalite yöneticisi verir. Kapanan kayıt değiştirilemez | `test_failure_opens_ncr_and_manager_decides`, `test_completed_inspection_is_locked`, `test_closed_ncr_is_locked` |
| R7 | Kararın uygulanması | İade, hurda ve yeniden işleme kararı stokta kendiliğinden uygulanır | `test_return_ships_the_rejected_lot_back`, `test_scrap_removes_the_lot_from_stock`, `test_rework_requires_new_inspection` |
| R8 | İzlenebilirlik | Seri numarasından bütün lotlara (As-Built, plandan farklar), lottan etkilenen uçaklara (geri çağırma) ulaşılır | `test_as_built_lists_every_level`, `test_as_built_shows_deviations`, `test_as_built_supplier_without_inspection`, `test_recall_scope` |
| R9 | Raporlama | Bekleyen işler, tedarikçi ret oranı ve aylık eğilim izlenir | `test_analysis_and_dashboard` |
| R10 | Yerli katkı göstergesi | Ürün ağacından malzeme maliyeti ağırlıklı oran hesaplanır | `test_local_content_uses_all_levels` |

## 4. Sınırlar

- **R10 resmî hesap değildir.** Yerli Malı Tebliği'ndeki oran, yerli girdi maliyetinin nihai
  maliyete bölümüdür ve mali müşavir onaylı cetvelle hesaplanır. Buradaki değer yalnızca
  doğrudan malzemeyi kapsar, işçilik ve genel gideri içermez.
- Modül AS9100 yaklaşımından esinlenir. Bir sertifikasyon veya uygunluk iddiası taşımaz.
- Kontrol sınırları ve ölçümler kurgudur, gerçek bir şartnameden alınmamıştır.
- Kapsam dışı: mühendislik değişiklik yönetimi (ECO), AS9102 ilk parça kontrol formları,
  kalibrasyon takibi, e-Fatura.
