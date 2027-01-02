# Havacılık Üretimi için Odoo 19 Demosu

Kurgu bir İHA üreticisinin satış siparişinden sevkiyata akışı ve Odoo Community'de bulunmayan
kalite katmanı: onaylı tedarikçi, giriş kontrol ve son kabul, karantina, kalibrasyon takibi,
uygunsuzluk (NCR), mühendislik değişikliği (ECO), geri çağırma ve As-Built kaydı.

![Kalite genel bakış](docs/img/genel-bakis.png)

Şirket, ürün, tedarikçi ve tutarların tamamı kurgudur.

**İlgili proje:** [Prepreg Süre Takibi (SAP CAP)](https://github.com/alissorucu/prepreg-out-time-cap).
Bu projede karbon kumaşın (prepreg) son kullanma tarihi izlenir. Dondurucunun dışında geçirdiği süreyi
izleyen uygulamayı ise SAP CAP ve Fiori elements ile ayrıca yazdım. İki proje birbirinden bağımsız çalışır.

## Ne hazır geliyor, ne geliştirildi?

| Odoo Community 19'dan gelen | Bu projede geliştirilen (`addons/aero_quality`) |
|---|---|
| Veritabanı, kullanıcılar, ekran altyapısı, API | Onaylı tedarikçi listesi ve satınalma kapısı |
| Satış, satınalma, stok, üretim (MRP), muhasebe | Giriş kontrol, son kabul ve kontrol planları |
| Lot/seri takibi, ürün ağacı, raf ömrü tarihi | Karantina: serbest olmayan lot ayrılamaz, kullanılamaz |
| | NCR: iade, hurda ve yeniden işleme kararı stokta uygulanır |
| | Ölçüm cihazı ve kalibrasyon: sapmış cihazdan şüpheli lotlara ve uçaklara iz sürme |
| | Mühendislik değişikliği: kilitli ürün ağacı, ikinci kişi onayı, açık emirlerin yönetimi |
| | İlk ürün kontrol raporu, As-Built PDF'i, geri çağırma kapsamı, yerli katkı göstergesi |
| | Gösterge paneli ve kalite analizi |

## Kurulum

Gerekenler: Docker Desktop ve Python 3.

```bash
./setup/kur.sh     # kurar; tekrar çalıştırılırsa modülü ve ana veriyi günceller, veri silmez
./setup/test.sh    # testleri ayrı bir veritabanında çalıştırır
```

Adres: http://127.0.0.1:8069, yalnızca bu bilgisayardan erişilir. Yönetici: `admin` / `admin`.
Rol kullanıcıları (satınalma, depo, üretim, tasarım mühendisi, kalite, kalite yöneticisi) ve demo parolaları:
[`data/04_res.users.csv`](data/04_res.users.csv).

| İş | Komut |
|---|---|
| Başlat | `docker compose up -d --wait` |
| Durdur (veri kalır) | `docker compose stop` |
| Yedek al | `mkdir -p backups && docker compose exec -T db pg_dump -U odoo -Fc havacilik_demo > backups/yedek.dump` |
| **Her şeyi sil** ve sıfırdan kur | `docker compose down -v && rm -f .env && ./setup/kur.sh` |

macOS, Docker'ın Desktop klasörüne erişimi için izin sorabilir. İzin verilmezse konteyner açılmaz.

Parolalar demo içindir. Bu kurulum internete açılmamalıdır.

## Klasörler

| Yol | İçerik |
|---|---|
| `addons/aero_quality` | Modül: Python, XML, OWL gösterge paneli, Türkçe çeviri, testler |
| `data/` | Ana veri. Odoo'nun içe aktarma ekranından da yüklenebilir |
| `scripts/` | JSON-2 API ile veri aktarımı ve örnek senaryo |
| `setup/` | Kurulum, geçmiş veri ve test betikleri |
| `docs/01-analiz-ve-kapsam.md` | Problem, süreç, gereksinimler, test eşlemesi, sınırlar |
| `docs/02-kullanici-kilavuzu.md` | Rol bazlı kullanım ve 8 dakikalık sunum akışı |
| `docs/03-rapor-sorgulari.md` | SQL sorguları (tedarikçi, geri çağırma, NCR, kalibrasyon, revizyon) |

## API anahtarı

`kur.sh`, 90 gün geçerli bir anahtar üretip `.env` dosyasına yazar (git'e girmez). Süresi dolarsa
`.env` içindeki `ODOO_API_KEY` satırını silip `kur.sh`'ı yeniden çalıştırın.

## Lisans

LGPL-3. Bkz. [`LICENSE`](LICENSE).
