# Kullanıcı Kılavuzu

## Roller

| Rol | Demo kullanıcısı | Yapabildiği |
|---|---|---|
| Satınalma | `satinalma` | Sipariş açar. Kritik parçayı yalnızca onaylı tedarikçiden onaylatabilir |
| Depo | `depo` | Mal kabul ve transfer yapar. Lotun kalite durumunu değiştiremez |
| Üretim | `uretim` | Üretim emrini yürütür. Yalnızca serbest lotları kullanabilir |
| Kalite Personeli | `kalite` | Kontrolü sonuçlandırır, NCR açar. Kabul sınırlarını değiştiremez |
| Kalite Yöneticisi | `kalite.yonetici` | NCR kararını verir, onaylı tedarikçileri ve kontrol planlarını yönetir |

Parolalar `veri/08_res.users.csv` dosyasındadır. Yetki: Ayarlar > Kullanıcılar > *Havacılık Kalite*.

## Günlük işler

**Güne başlarken.** Havacılık Kalite > Genel Bakış. Kutulara ve çubuklara tıklayınca ilgili kayıtlar açılır.

**Kontrol.** Havacılık Kalite > Kontroller. Bekleyen kaydı açın, ölçümleri ve uygunluk sertifikası
numarasını girin.
- Hepsi uygunsa **Kabul Et ve Lotu Serbest Bırak**.
- Değilse **Reddet ve NCR Aç**: lot reddedilir, NCR ölçülen değerle açılır.

Şüphe varsa lot ekranındaki **Kontrol İste**, serbest bir lotu yeniden karantinaya alır.

**Uygunsuzluk.** **İncelemeye Al**, kök nedeni ve kararı girin. Yönetici **Kararı Uygula ve Kapat** der.

| Karar | Stokta ne olur |
|---|---|
| Olduğu Gibi Kullan (Sapma İzni) | Lot serbest kalır. Karar As-Built kaydında görünür |
| Yeniden İşle ve Tekrar Kontrol Et | Lot karantinaya döner, yeni kontrol açılır |
| Tedarikçiye İade | Bu lot için iade sevkiyatı hazırlanır, depo sevk eder |
| Hurda | Lot stoktan hemen düşülür |

**As-Built.** Stok > Ürünler > Partiler / Seri Numaraları > uçağın seri numarası > **As-Built**.

**Geri çağırma.** Aynı listeden hammadde lotunu açın > **Takıldığı Ürün**. Lottan etkilenen bütün alt
montaj ve uçaklar listelenir.

## Sık karşılaşılan mesajlar

| Mesaj | Çözüm |
|---|---|
| "geçerli bir tedarikçi onayı yok" | Onaylı Tedarikçiler'de onayın süresini ve kapsamını kontrol edin |
| "son kullanıcı belgesi numarası gerekli" | Siparişteki İhracat Lisansı alanını doldurun |
| "Kalite durumu: Karantina" | Lotun kontrolü bekliyor |
| "Raf ömrü ... doldu" | Başka lot seçin veya lotu hurdaya ayırın |
| "uygunluk sertifikası numarası zorunludur" | Kritik parçada tedarikçinin sertifika numarasını girin |

## 5 dakikalık sunum akışı

1. **Problem (30 sn).** Standart ERP parçanın geldiğini bilir. Havacılıkta uygun olduğunu da
   kanıtlaması gerekir. Genel Bakış ekranını gösterin.
2. **Satınalma kapısı** (`satinalma`). Satınalma > Alım Teklif Talebi > tedarikçisi `Demo Elektronik Dağıtım` olan taslak. Fiyat daha düşük, ama
   sarı uyarı nedeni söyler ve **Siparişi Onayla** engellenir.
3. **Kontrol** (`kalite`). `PRP-2612-A` kaydında reçine oranına 40 girin (sınır 33-37), **Reddet ve NCR Aç**.
4. **Karar** (`kalite.yonetici`). `INS-2612-A` için açık NCR'de kök nedeni ve **Tedarikçiye İade** kararını
   girip kapatın. İade sevkiyatının hazırlandığını gösterin.
5. **As-Built.** `DH100-0001` raporunda son kabulü ve servo lotunun sapma iznini gösterin.
6. **Geri çağırma.** `PRP-2611-A` lotunda **Takıldığı Ürün**: gövde, kanatlar ve uçak.

3. ve 4. adım veriyi değiştirir. Öncesinde README'deki komutla yedek alın.
