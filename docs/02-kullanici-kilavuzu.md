# Kullanıcı Kılavuzu

## Roller

| Rol | Demo kullanıcısı | Yapabildiği |
|---|---|---|
| Satınalma | `satinalma` | Sipariş açar. Kritik parçayı yalnızca onaylı tedarikçiden onaylatabilir |
| Depo | `depo` | Mal kabul ve transfer yapar. Lotun kalite durumunu değiştiremez |
| Üretim | `uretim` | Üretim emrini yürütür. Yalnızca serbest lotları kullanabilir |
| Tasarım Mühendisi | `muhendis` | Ürün ağacını yönetir, mühendislik değişikliği açar. Kendi değişikliğini onaylayamaz |
| Kalite Personeli | `kalite` | Kontrolü sonuçlandırır, NCR açar, kalibrasyon kaydeder. Kabul sınırlarını değiştiremez |
| Kalite Yöneticisi | `kalite.yonetici` | NCR ve mühendislik değişikliği kararını verir, ilk ürünü kabul eder, ürünlerin kalite sınıfını, onaylı tedarikçileri, cihazları ve kontrol planlarını yönetir |

Parolalar `data/04_res.users.csv` dosyasındadır. Yetki: Ayarlar > Kullanıcılar > *Havacılık Kalite*.

## Günlük işler

**Güne başlarken.** Havacılık Kalite > Genel Bakış. Kutulara ve çubuklara tıklayınca ilgili kayıtlar açılır.

**Kontrol.** Havacılık Kalite > Kontroller. Bekleyen kaydı açın, ölçümleri ve uygunluk sertifikası
numarasını girin. Ölçüm cihazı plandan gelir. Başka cihaz kullandıysanız değiştirin: listede yalnızca
kalibrasyonu geçerli olanlar çıkar.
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

**Kalibrasyon.** Havacılık Kalite > Kalibrasyon > Kalibrasyonlar > **Yeni**. Cihazı, sertifika numarasını
ve laboratuvarın cihazı nasıl bulduğunu girip **Onayla** deyin.

| Bulunduğu durum | Sonuç |
|---|---|
| Tolerans İçinde | Cihaz yeni bitiş tarihine kadar kullanılır |
| Tolerans Dışı, Ayarlandı | Cihaz kullanılır, ama önceki kalibrasyondan bu yana kabul ettiği lotlar şüphelidir |
| Tolerans Dışı, Hizmet Dışı | Lotlar aynı şekilde şüphelidir, cihaz kontrollerde seçilemez |

**Şüpheli** düğmesi kontrolleri, **Etkilenen Ürün** bu lotları içeren montaj ve uçakları açar. Kalite
yöneticisi **Stoktaki Lotları Geri Çek** ile henüz kullanılmamış lotları karantinaya alır.

**Mühendislik değişikliği.** Üretim yapılmış kritik ürün ağacı kilitlidir. Ürün ağacındaki
**Mühendislik Değişiklikleri** düğmesinden yeni kayıt açın. Değişikliğin nedeni bir uygunsuzluksa
Üretim > Ürünler > Uygunsuzluklar'da NCR'yi açıp oradaki aynı düğmeyi kullanın: neden ve NCR dolu gelir.
1. Mühendis: **Yeni Revizyon Oluştur**, bileşenleri değiştir, gerekçeyi ve açık üretim emirlerinin
   ne olacağını yaz, **Onaya Gönder**.
2. Kalite yöneticisi: farkları, birim maliyet ve yerli katkı etkisini incele. **Onayla ve Yayımla**,
   **Geri Gönder** veya **Reddet**.

**İlk ürün.** Yeni revizyonla üretilen ilk kritik ürünün son kabulünü yalnızca kalite yöneticisi yapabilir.
Kontrol tamamlanınca **İlk Ürün Raporu** alınabilir.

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
| "kontrolde kullanılamaz. Kalibrasyon durumu: ..." | Kalibrasyonu geçerli başka bir cihazla ölçün |
| "kritik bir ürünün yayımlanmış revizyonudur" | Ürün ağacını değiştirmek yerine mühendislik değişikliği açın |
| "yayımlanmış bir revizyon değil" | Üretim emrinde geçerli revizyonu seçin |
| "ilk ürün kontrolüdür" | Kabulü kalite yöneticisi yapmalı |

## 8 dakikalık sunum akışı

1. **Problem (30 sn).** Standart ERP parçanın geldiğini bilir. Havacılıkta uygun olduğunu da
   kanıtlaması gerekir. Genel Bakış ekranını gösterin.
2. **Satınalma kapısı** (`satinalma`). Satınalma > Alım Teklif Talebi > tedarikçisi `Demo Elektronik Dağıtım` olan taslak. Fiyat daha düşük, ama
   sarı uyarı nedeni söyler ve **Siparişi Onayla** engellenir.
3. **Kontrol** (`kalite`). `PRP-2612-A` kaydında reçine oranına 40 girin (sınır 33-37), **Reddet ve NCR Aç**.
4. **Karar** (`kalite.yonetici`). `INS-2612-A` için açık NCR'de kök nedeni ve **Tedarikçiye İade** kararını
   girip kapatın. İade sevkiyatının hazırlandığını gösterin.
5. **As-Built.** `DH100-0001` raporunda son kabulü ve servo lotunun sapma iznini gösterin.
6. **Geri çağırma.** `PRP-2611-A` lotunda **Takıldığı Ürün**: gövde, kanatlar ve uçak.
7. **Sapmış cihaz** (`kalite`). Kalibrasyonlar'daki taslak: `MLT-01` multimetresi düşük okuyor. Şüpheli kontrolleri
   ve etkilenen ürünleri gösterin, **Onayla**. Sonra `kalite.yonetici` ile **Stoktaki Lotları Geri Çek**.
8. **Mühendislik değişikliği** (`kalite.yonetici`). Kanadın Rev.B değişikliğinde farkları ve maliyeti gösterin,
   **Onayla ve Yayımla**. Bekleyen üretim emrinin 28 cıvatayla Rev.B'ye geçtiğini gösterin.

3, 4, 7 ve 8. adımlar veriyi değiştirir. Öncesinde README'deki komutla yedek alın.
