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
| Ölçüm cihazı sapmış çıktı. Onunla hangi lotları kabul ettik? | Kalite, denetçi | Yok |
| Bu uçak hangi revizyonla üretildi, değişikliği kim onayladı? | Mühendislik, müşteri | Yok |
| Ürünün yerli katkı oranı kabaca kaç? | Yönetim, teklif ekibi | Yok |

Odoo'nun Kalite ve PLM uygulamaları yalnızca Enterprise sürümündedir. Bu demo, eksik kalan
kalite katmanını Community üzerinde `aero_quality` modülüyle kurar.

## 2. Hedef süreç

```
Satış siparişi (1 adet DH-100)
  -> İhtiyaç planlama: çok seviyeli ürün ağacı, eksik malzemeler
  -> Satınalma      [KAPI 1: kritik parça yalnızca onaylı tedarikçiden]
  -> Mal kabul      -> lot otomatik KARANTİNA
  -> Giriş kontrol  [KAPI 2: yalnızca kalibrasyonu geçerli cihazla ölçüm]
        kabul       -> lot SERBEST -> depoya transfer
        ret         -> lot RET     -> NCR -> karar
                                       iade          -> tedarikçiye sevk belgesi
                                       hurda         -> stoktan düşülür
                                       yeniden işle  -> karantina, yeni kontrol
                                       sapma izni    -> serbest, As-Built'te görünür
  -> Üretim         [KAPI 3: yalnızca serbest ve raf ömrü dolmamış lot, yayımlanmış revizyon]
  -> Seri numaralı uçak -> KARANTİNA -> son kabul -> SERBEST
  -> Sevkiyat       [KAPI 4: son kabulü olmayan uçak çıkamaz] + As-Built kaydı
```

Ana akışı besleyen iki süreç:

```
Kalibrasyon sonucu
  tolerans içinde  -> cihaz kullanılabilir
  tolerans dışı    -> önceki kalibrasyondan bu yana o cihazla kabul edilen lotlar
                        stokta olan     -> karantina, yeni kontrol
                        üretime girmiş  -> etkilenen alt montaj ve uçaklar listelenir

Mühendislik değişikliği (mühendis açar, kalite yöneticisi karar verir)
  mevcut revizyon -> kopya (Rev.B, arşivde) -> bileşen değişikliği -> onaya gönder
        onay  -> Rev.A arşive, Rev.B geçerli, açık emirler karara göre
              -> Rev.B ile üretilen ilk ürün: ilk ürün kontrolü
```

## 3. Gereksinimler ve testler

Testler `addons/aero_quality/tests` altındadır ve satınalma, depo, üretim, mühendislik, kalite personeli
ve kalite yöneticisi rollerindeki kullanıcılarla çalışır.

| No | Gereksinim | Kabul ölçütü | Test |
|---|---|---|---|
| R1 | Parça sınıfı | Ürün "Standart / Kritik / Uçuş Emniyeti Kritik" olarak işaretlenir. Kalite sınıflandırmasını yalnızca kalite yöneticisi değiştirir | `test_only_quality_changes_the_classification` |
| R2 | Onaylı tedarikçi | Onayı olmayan, askıda veya süresi dolmuş tedarikçiye kritik parça siparişi onaylanamaz. Satınalma nedeni taslakta görür, süresi dolacak onay hatırlatılır | `test_critical_part_needs_approved_supplier`, `test_buyer_is_warned_before_confirming`, `test_expired_or_suspended_approval_blocks`, `test_approval_scope`, `test_expiring_approval_is_reminded_once` |
| R3 | İhracat kontrolü | İşaretli parça, belge numarası girilmeden sipariş edilemez | `test_export_controlled_part_needs_document` |
| R4 | Kontrol | Kontrol zorunlu ürün teslim alınınca veya üretilince her lot için kontrol açılır | `test_receipt_opens_inspection`, `test_product_needs_final_acceptance_before_delivery`, `test_released_lot_can_be_inspected_again` |
| R5 | Kalite kapısı | Serbest olmayan veya raf ömrü dolan lot ayrılamaz, üretime ve müşteriye çıkamaz. Durum ve kabul sınırı elle değiştirilemez | `test_unchecked_lot_cannot_leave_quarantine`, `test_only_usable_lots_are_reserved`, `test_unreleased_lot_cannot_be_consumed`, `test_expired_lot_cannot_be_consumed`, `test_status_cannot_be_written_directly`, `test_inspector_cannot_change_criteria` |
| R6 | Uygunsuzluk (NCR) | Ret, NCR açar. Kararı kök nedenle birlikte yalnızca kalite yöneticisi verir. Kapanan kayıt değiştirilemez | `test_failure_opens_ncr_and_manager_decides`, `test_completed_inspection_is_locked`, `test_closed_ncr_is_locked` |
| R7 | Kararın uygulanması | İade, hurda ve yeniden işleme kararı stokta kendiliğinden uygulanır | `test_return_ships_the_rejected_lot_back`, `test_scrap_removes_the_lot_from_stock`, `test_rework_requires_new_inspection` |
| R8 | İzlenebilirlik | Seri numarasından bütün lotlara (As-Built, plandan farklar), lottan etkilenen uçaklara (geri çağırma) ulaşılır | `test_as_built_lists_every_level`, `test_as_built_shows_deviations`, `test_as_built_supplier_without_inspection`, `test_recall_scope` |
| R9 | Raporlama | Bekleyen işler, tedarikçi ret oranı ve aylık eğilim izlenir | `test_analysis_and_dashboard` |
| R10 | Yerli katkı göstergesi | Ürün ağacından malzeme maliyeti ağırlıklı oran hesaplanır | `test_local_content_uses_all_levels` |
| R11 | Kalibrasyon | Kalibrasyonu olmayan, süresi dolmuş veya sapmış cihazla yapılan ölçümle lot kabul de ret de edilemez. Yaklaşan kalibrasyon hatırlatılır | `test_only_a_calibrated_instrument_counts`, `test_required_instrument_cannot_be_left_out`, `test_calibration_status`, `test_due_calibration_is_reminded_once` |
| R12 | Sapmış cihazdan iz sürme | Tolerans dışı bulunan cihazla önceki kalibrasyondan bu yana kabul edilen lotlar ve bunları içeren ürünler listelenir. Stoktakiler tek adımda karantinaya alınır | `test_out_of_tolerance_traces_back_to_lots_and_products`, `test_later_calibration_does_not_hide_the_suspects` |
| R13 | Revizyon kilidi | Kritik ürünün kullanılmış ürün ağacı değiştirilemez, yanına ikincisi açılamaz. Yayımlanmamış revizyonla üretim başlatılamaz | `test_used_revision_is_locked`, `test_standard_product_is_not_locked`, `test_unreleased_revision_cannot_be_built` |
| R14 | Değişiklik onayı | Onaylayan, farkları ve maliyet etkisini görür. Kendi talebini onaylayamaz. Onaya gönderilen içerik değişmez | `test_approval_replaces_the_revision`, `test_four_eyes`, `test_submitted_change_is_frozen`, `test_rejected_change_never_applies`, `test_change_starts_from_a_nonconformance` |
| R15 | Açık üretim emirleri | Taslak emirler yeni revizyona geçer, başlamış emirler eskisiyle biter, onaylanmış emirler için karar değişiklikte verilir | `test_open_orders_follow_the_decision` |
| R16 | İlk ürün kontrolü | Her revizyonun ilk ürününü kalite yöneticisi kabul eder. Parça, malzeme ve ölçüm dökümü tek raporda verilir | `test_first_article_of_each_revision`, `test_first_article_lists_each_material_once` |

## 4. Sınırlar

- **R10 resmî hesap değildir.** Yerli Malı Tebliği'ndeki oran, yerli girdi maliyetinin nihai
  maliyete bölümüdür ve mali müşavir onaylı cetvelle hesaplanır. Buradaki değer yalnızca
  doğrudan malzemeyi kapsar, işçilik ve genel gideri içermez.
- Modül AS9100 yaklaşımından esinlenir. Bir sertifikasyon veya uygunluk iddiası taşımaz.
- Kontrol sınırları ve ölçümler kurgudur, gerçek bir şartnameden alınmamıştır.
- İlk ürün raporu AS9102 formlarının mantığını izler (parça, malzeme, karakteristik), resmî formların
  yerine geçmez.
- Revizyon kilidi bileşenleri kapsar. Operasyon ve iş merkezi değişiklikleri kilide dahil değildir.
- Sapmış cihaz bulunduğunda üretime girmiş lotlar kendiliğinden karantinaya alınmaz. Etkilenen her
  ürün için kararı kalite yöneticisi verir.
- Kapsam dışı: çizim ve CAD yönetimi, saha servis kayıtları, e-Fatura.
