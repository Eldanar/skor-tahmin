# Skor Tahmin

Süper Lig ve 7 Avrupa ligi (Premier League, La Liga, Bundesliga, Serie A, Ligue 1,
Eredivisie, Liga Portugal) için maç skoru tahmin programı. Bu ülkelerin kupaları ile
Şampiyonlar Ligi, Avrupa Ligi ve Konferans Ligi maçları da tahmin edilir (en az bir
takımı bu 8 ligden olan maçlar). Türkiye Kupası veri kaynağında olmadığı için yok.

## Kurulum ve kullanım

```bash
pip install -r requirements.txt

python tahmin.py fikstur                       # önümüzdeki maçlar, tüm ligler
python tahmin.py fikstur --lig T1 E0 --csv hafta.csv
python tahmin.py mac T1 Galatasaray Fenerbahce --matris
python tahmin.py mac T1 Besiktas Trabzon --oran 1.95 3.60 3.90
python tahmin.py guc T1                        # takım güç sıralaması
python tahmin.py test --ayarla                 # geriye dönük test + parametre ayarı (~2-3 dk)
python tahmin.py gunluk                        # günün tahmin mesajı (ekrana)
python tahmin.py karne                         # sonuçlanan tahminlerin karnesi (ekrana)
```

Takım adları football-data.co.uk yazımıyla eşleşir (Fenerbahce, Besiktas, Man City...).
Yarım yazarsan en yakın adı bulmaya çalışır.

## Telegram botu (GitHub üzerinde otomatik)

Bot her sabah **08:17 (TR)** saatinde GitHub Actions'ta kendiliğinden çalışır:

1. **Karne:** Sonucu açıklanan tahminleri puanlar ve gönderir (✅/❌ 1X2, 🎯 tam skor,
   güven seviyesine göre isabet). Sonuçlar ESPN'den alındığı için dünün maçları ertesi sabah puanlanır. Ertelenen maçlar atlanır.
2. **Haftalık karne:** Geçen haftanın (Pzt–Paz) özeti, tüm sonuçlar gelince (en geç perşembe) bir kez.
3. **Günün tahminleri:** Bugünün maçları, Türkiye saatiyle, güven seviyesine göre işaretli
   (🟢 yüksek ≥%70, 🟡 orta %55-70, ⚪ düşük).

### Nöbetçi (zamanlama güvencesi)

GitHub'ın zamanlanmış işleri (cron) bazen saatlerce gecikiyor ya da hiç çalışmıyor. "Nöbetçi" işi
(`.github/workflows/nobetci.yml`, `tools/nobetci.py`) sürekli açık kalır ve 5 dakikada bir kontrol eder:
08:15'ten sonra günün mesajı gitmemişse "Günlük tahmin ve karne"yi, 08:00–01:40 arası canlı takip
kapalıysa onu başlatır. ~5,5 saatte bir kendini yeniler; zincir koparsa 3 saatte bir cron yeniden kurar.
Elle başlatmak için: Actions → Nöbetçi → Run workflow.

### Canlı takip (maç saatlerinde)

*Canlı takip* işi 08:00–01:30 arası yarım saatte bir uyanır. Yaklaşan ya da süren maç
varsa maçlar bitene kadar açık kalır ve ~3 dakikada bir şunları yapar:

- **Maça 1 saat kala kontrol:** Tahmin güncel oranlarla yeniden hesaplanır. Sonuç
  değişirse, güven belirgin düşerse ya da `MIN_GUVEN` eşiğinin altına inerse
  ("geri çekildi") bildirir.
- **Canlı tahmin:** Devre arasında ve 70. dakikada skor, kalan süre ve kırmızı kartlara
  göre maç sonu olasılıkları yeniden hesaplanır. %72-93 arası en güçlü seçenek gönderilir
  (maç sonucu, Alt/Üst, KG, çifte şans). İkinci golle tutan bir "Üst 1.5" gibi erken
  kesinleşenler hemen bildirilir.
- **Maç sonu:** Sonuç, tahmin ve canlı tahminlerin durumu maç biter bitmez gelir.
- **Komutlar:** `/bugun`, `/canli`, `/karne`, `/yardim`. Bot açıkken saniyeler içinde,
  değilse 08:00–01:30 arası en geç yarım saatte cevaplanır.

Bu iş maç saatlerinde saatlerce açık kaldığı için depo **public** olmalı. Public depolarda
GitHub Actions ücretsiz ve sınırsızdır, gizli depolarda ayda 2000 dakika ile sınırlıdır.
Telegram token ve chat id public depoda da gizli kalır.

Tüm tahminler `tahminler/YYYY-AA-GG.json` dosyalarına kaydedilip depoya işlenir.
Yani botun geçmiş performansı her zaman depoda durur.

### Günün kuponları

Sabah mesajında her maçın oranı yazılır ve üç kupon önerilir:

| Kupon | Maç sayısı | Nasıl seçilir |
|---|---|---|
| 🔒 Banko | 1 | Günün en olası seçimi; yalnız İddaa'da tek oynanabilen (MBS 1) maçlardan |
| ⚖️ Standart | 3 | O sayıda maçla modelin en olası bulduğu kombinasyon |
| 🚀 Yüksek oranlı | 4 | 〃 |

Toplam oran eşiği yoktur; tek oran kuralı **her seçimin oranının en az 1.30** olmasıdır.
Seçimler maç sonucu (1/X/2) ya da 2.5 Alt/Üst olabilir. Kupona yalnız **botun beklediği taraf** girer:
maç sonucunda en olası sonuç, Alt/Üst'te ihtimali %50'yi geçen taraf (oran yüksek diye botun kendisinin
de az olası gördüğü seçim alınmaz). Yeterli sayıda uygun maç yoksa o kupon çıkmaz. Oranlar **tahmini İddaa oranlarıdır** (aşağıya bakın). Kuponlar `tahminler/kuponlar.json`'a kaydedilir; maçlar
bitince karnede ✅/❌ olarak puanlanır, ertelenen maç iade sayılır. Haftalık karnede her
kupon türüne 1 birim yatırılsaydı ne kazanılıp kaybedileceği gösterilir.
Maç sayıları `skor_tahmin/kupon.py` içindeki `KINDS` listesinden değiştirilebilir.

### Açılış animasyonu

Bota /start yazılınca `assets/acilis_ikili.mp4` komut listesiyle gönderilir. Animasyonda bir Galatasaraylı
ve bir Beşiktaşlı çizgi film taraftar topa aynı anda vurur ("İKİLİ ŞUT!"), top patlar, dolarlar fışkırır.
`python tools/acilis_ikili.py` ile yeniden üretilir (ffmpeg gerekir). Eski tek toplu animasyon
`assets/acilis.mp4` hâlâ duruyor (`tools/acilis_animasyon.py`).
Botun ilk açılışta görünen tanıtım ekranına koymak için: BotFather → /mybots → bot → Edit Bot →
Edit Description Picture → bu dosyayı yükle.

### Akşam kupon tazelemesi

Her gün 18:45'ten sonra canlı takip işi başlamamış maçların oranlarını yeniden alır ve kuponları
güncel oranlarla yeniden kurar. Kuponlar değiştiyse "🔄 GÜNCELLEME · Akşam kuponları" mesajı gelir;
değişmediyse mesaj atılmaz. İçinde başlamış maç olan sabah kuponu olduğu gibi kalır. The Odds API
kredisi sabah mesajına ve bu tazelemeye ayrılır: maça 1 saat kala yapılan kontrol kayıttaki oranları kullanır.

### Tahmini İddaa oranları

İddaa oranları otomatik okunamadığı için mesajlardaki oranlar Avrupa bahis sitelerinin ortalama
oranlarından hesaplanır: sitelerin payı çıkarılıp İddaa'nın payı eklenir. 18 Aralık 2026'da 25 gerçek
İddaa oranıyla ölçüldü: tek maç oynanabilen maçlarda pay ~%17, alt lig takımlı kupa maçlarında ~%21,5,
ve pay bütün seçeneklere orantılı dağıtılıyor. Normal maçlarda sapma genelde 0.01–0.10'dur. Paylar
`skor_tahmin/kupon.py` içindeki `IDDAA_MARJ` sabitlerindedir.

### 1.30 kuralı

(Tahmini İddaa) oranı 1.30'un altında olan hiçbir tahmin verilmez:
- **Sabah mesajı:** Maç sonucu tahmininin oranı 1.30'un altındaysa (ör. Inter 1.29) botun beklediği
  2.5 Alt/Üst tarafı verilir (oranı 1.30 ve üstüyse); o da yoksa maç "tahmin verilmeyen maçlar"
  satırında anılır. Karnede yalnız verilen tahminler sayılır.
- **Canlı:** Adil oranı 1.30'un altında kalan (ihtimali %77'yi geçen) canlı tahmin gönderilmez.

### Maç öncesi analiz notları

Her maçın altına, durum dikkat çekiciyse kısa notlar eklenir (`skor_tahmin/analiz.py`):

- 🔋 **Maç yoğunluğu:** takım en fazla 3 gün önce oynadıysa (özellikle Avrupa'da) ve
  rakibi daha çok dinlendiyse. Kaynak: ESPN'deki son 7 günün tüm lig/kupa/Avrupa maçları.
- 🔄 **Yakında Avrupa maçı:** 4 gün içinde Avrupa maçı olan takım (rotasyon olabilir).
- 📊 **Puan durumu:** lider / zirve yarışı / Avrupa sırası / düşme hattı / baskısız orta sıra
  (ESPN puan durumu ve bölgeleri; en az 8 maç oynanmışsa).

Kuponlarda, rakibinden en az 2 gün az dinlenmiş (yorgun) takımın ya da sezonun son
10 maçında baskısız orta sıradaki takımın düşme/zirve yarışındaki rakibine karşı galibiyeti
seçilmez. Tahmin olasılıkları değiştirilmez; oranlar bu bilgilerin çoğunu zaten içerir.

### Kurulum (bir kerelik)

1. **Telegram botu oluştur:** Telegram'da `@BotFather`'a `/newbot` yaz, bir isim ver.
   Sana verdiği **token**'ı kopyala. Sonra kendi botunu aç ve `/start` yaz.
2. **Token'ı GitHub'a ekle:** Depoda *Settings → Secrets and variables → Actions →
   New repository secret*. Adı: `TELEGRAM_BOT_TOKEN`, değeri: token.
3. **Chat id'ni bul:** Canlı takip açıkken (08:00–01:30 arası, en geç yarım saat içinde)
   botuna `/id` yaz; bot chat id'ni söyler. Bunu `TELEGRAM_CHAT_ID` adıyla secret olarak ekle.
4. **Dene:** *Actions* → **Günlük tahmin ve karne** → *Run workflow*. Telegram'a mesaj gelmeli.

### Başka kişileri eklemek

Eklemek istediğin kişi botu Telegram'da açıp **Başlat**'a bassın (ya da `/id` yazsın). Bot
ona chat id'sini söyler (08:00–01:30 arası, en geç yarım saat içinde). `TELEGRAM_CHAT_ID`
secret'ını virgülle ayrılmış liste olarak güncelle: `123456789,987654321`. Herkese ayrı özel
mesaj gider; komutlara soran kişiye cevap verilir. Bir gruba göndermek için grubun id'sini
(eksiyle başlar) aynı listeye ekleyebilirsin.

Not: Depo public olduğu için Actions çıktıları da herkese açıktır; bot chat id'leri ya da
isimleri çıktıya yazmaz.

İsteğe bağlı: *Settings → Secrets and variables → Actions → Variables* altında
`MIN_GUVEN` = `orta` dersen mesajda yalnızca orta ve yüksek güvenli maçlar gösterilir.

Belirli bir günün tahminini önceden görmek için: *Actions → Günlük tahmin ve karne →
Run workflow* ve `tarih` alanına günü yaz (ör. `2026-12-19`). O günün sabahı tahmin,
güncel oranlarla yeniden hesaplanıp gönderilir.

## Veri: nereden geliyor?

| Kaynak | Ne alıyoruz | Neden |
|---|---|---|
| football-data.co.uk `mmz4281/<sezon>/<lig>.csv` | Son 4 sezonun sonuçları, şutlar, isabetli şutlar, 10+ bahis şirketinin oranları | Ücretsiz, API anahtarı yok, Süper Lig dahil, düzenli güncelleniyor |
| ESPN skor servisi (`site.api.espn.com`) | Lig, kupa ve Avrupa fikstürü (haftalar öncesinden), sonuçlar (maç biter bitmez), DraftKings oranları | football-data fikstürü maçlara ancak 1-2 gün kala yayınlıyor, kupaları hiç kapsamıyor |
| football-data.co.uk `fixtures.csv` | Lig maçlarının bahis oranları (çok şirketin ortalaması) | Lig maçlarında öncelikli |
| The Odds API (`the-odds-api.com`, isteğe bağlı) | Avrupa bürolarının oranları (Pinnacle dahil); her büronun marjı ayrı çıkarılıp ortalanır | Kupa/Avrupa maçlarında birincil; lig maçında football-data oranı yoksa kullanılır. Yoksa ESPN (DraftKings) |

**The Odds API kurulumu (isteğe bağlı):** the-odds-api.com'da ücretsiz plana kaydol, e-postayla
gelen anahtarı GitHub'da `ODDS_API_KEY` adıyla secret olarak ekle, sonra *Actions → Oran servisi
testi → Run workflow* ile dene. Ücretsiz plan ayda 500 kredi verir (bir turnuva sorgusu 2 kredi);
bot kalan krediyi ayın kalan günlerine bölerek günlük sınır uygular, sınır dolunca ESPN oranına
döner. Kullanım `tahminler/oran_kota.json` dosyasında görülür.

ESPN ve football-data takım adlarını farklı yazar ("Istanbul Basaksehir" / "Buyuksehyr").
Eşleşme tablosu `skor_tahmin/isimler.json` dosyasındadır ve geçmiş maçların tarih + skor
eşleşmesinden otomatik üretilir. Yeni sezonda yükselen takımlar için bir kez
`python tahmin.py isim-esle` çalıştırmak yeterli. Tabloda olmayan bir takım çıkarsa bot
benzerlikle eşleştirmeye çalışır ve çıktıda uyarı verir.

İndirilen dosyalar `data/` klasöründe tutulur. Güncel sezon 12 saatte bir, fikstür 3 saatte bir yenilenir.

## Analiz: nasıl tahmin ediyor?

1. **Dixon-Coles modeli.** Her takımın bir hücum ve bir savunma gücü var. Ev sahibinin
   gol beklentisi `exp(ortalama + ev avantajı + hücum_ev + savunma_dep)` ile hesaplanır.
   Goller Poisson dağılımıyla modellenir. Poisson'un yanlış tahmin ettiği düşük skorlar
   (0-0, 1-1, 1-0, 0-1) "rho" katsayısıyla düzeltilir. Sonuçta 0-0'dan 10-10'a kadar
   her skorun olasılığını veren bir matris elde edilir.
2. **Zaman ağırlığı.** Eski maçlar `exp(-xi × gün)` oranında daha az sayılır. Böylece
   güncel form öne çıkar. Ayarlanan değer xi=0.004, yani yaklaşık 6 aylık yarı ömür.
3. **İsabetli şut düzeltmesi (basit xG).** Model gol sayısının yanında isabetli şutları da
   hedef olarak kullanır: `y = α·gol + (1-α)·isabetli_şut·lig_dönüşüm_oranı`. Bu şans
   faktörünü biraz törpüler.
4. **Piyasa harmanı.** Maçın oranı varsa marjı temizlenmiş piyasa olasılığı modelle
   harmanlanır: %60 piyasa, %40 model (`config.json` → `market_w`). Testte en iyisi %90 piyasaydı;
   18.12.2026'da kullanıcı isteğiyle modelin payı artırıldı (2025/26 sezonunda 1X2 isabeti
   %53.7 → %53.2, fark küçük). Skor matrisi yeni 1X2 olasılıklarına göre yeniden ölçeklenir.
5. **Kupa ve Avrupa maçları.** İki takım aynı ligdense lig modeli + oranlar kullanılır.
   Farklı liglerden ya da alt ligden bir takım varsa model iki takımı karşılaştıramaz:
   bu durumda skor dağılımı yalnız oranlardan çıkarılır (1X2 ve 2.5 Alt/Üst oranlarını
   tutturan gol beklentileri bulunur). Mesajda 📈 ile işaretlenir. Kupa tahminleri ve
   karnesi 90 dakikaya göredir; uzatmaya giden maçta karnede son skor ayrıca gösterilir.
6. **Çıktılar.** Tahmini skor (en olası sonucun içindeki en olası skor), xG, 1/X/2,
   2.5 Üst, KG Var, en olası 4 skor ve oranlar verildiyse "değerli" görünen seçenek.

Bütün parametreler (xi, α, piyasa ağırlığı) bir önceki sezonda ayarlanır ve sonraki
sezonda test edilir. Test, her haftayı yalnızca o haftadan önceki verilerle tahmin
eder (walk-forward), yani gelecek bilgisi sızmaz.

## Sonuçlar (8 lig toplamı, haftalık walk-forward)

Güven seviyesine göre (2025/26): 🟢 yüksek %80 tuttu (ort. oran 1.25), 🟡 orta %66
(1.56), ⚪ düşük %45. Yüksek isabet düşük oranlı favorilerden geliyor ve kâr anlamına gelmiyor.

| Sezon | Maç | 1X2 isabet | Tam skor | 2.5 Alt/Üst | RPS (düşük iyi) |
|---|---|---|---|---|---|
| 2025/26 | 2658 | %53.7 | %11.9 | %57.3 | 0.1936 |
| 2026/27 (bugüne kadar) | 1091 | %54.4 | %9.9 | %61.0 | 0.199 |

Aynı sezonlarda yalnızca model RPS 0.1986 aldı, yalnızca piyasa 0.1934. Kısacası:

- **Tek başına istatistik modeli bahis piyasasından biraz daha kötü.** Bu normal: oranlar
  sakatlık, kadro ve haber gibi bizim görmediğimiz bilgileri de içeriyor.
- Harman 1X2'de neredeyse piyasa kadar iyi. Modelin asıl katkısı **skor dağılımı**
  (tam skor, alt/üst, KG) ve **oranı olmayan maçlar**.
- **"Değer bahsi" simülasyonu 2025/26'da 560 bahiste yaklaşık %-30 getiri verdi.**
  Bu programla bahisçiyi sistematik olarak yenmeyi bekleme. Değerli görünen işaretini
  kazanç sinyali olarak kullanma.
- Tam skor tahmini doğası gereği zor. En olası skorun olasılığı genelde %10-13, maçların
  ~%10-12'sinde tutuyor.

## Bilinen sınırlar / sonraki adımlar

- Yeni yükselen takımların sezon başında verisi az. Bu durumda program uyarı veriyor.
- Kadro, sakatlık ve kart bilgisi yok. Bir API (ör. API-Football) eklenebilir.
- Gerçek xG verisi (Understat, FBref) ile şut düzeltmesi iyileştirilebilir.
- Tahminleri Türkçe yorumlayan bir LLM katmanı eklenebilir. Rakamları üreten bu
  istatistik modeli olmalı, LLM yalnızca anlatmalı.
