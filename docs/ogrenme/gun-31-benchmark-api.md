# Gün 31: Benchmark tabloları ve API

Gün 30'da deneyler komut satırından, dosyalarla çalışıyordu. Bugün aynı işi veritabanına ve
API'ye taşıyoruz. Web uygulaması (Gün 35) bir deney başlatabilecek, ilerlemesini izleyebilecek
ve cevapları okuyabilecek. Hosted modeller token başına para aldığı için, deneyin bütçeyi
aşmasını engelleyen bir kural da ekledik.

## 1. Beş tablo

| Tablo | Ne tutar |
|---|---|
| `datasets` | Veri setinin adı, sürümü, belge listesi, durumu (`draft`/`published`) |
| `evaluation_cases` | Her soru; `questions.jsonl`'daki bir satır, JSONB olarak |
| `benchmark_experiments` | Deney: hangi veri seti, hangi sorular, bütçe, harcanan, durum |
| `benchmark_runs` | Deneydeki her ayar ve başlarken yazılan meta bilgisi |
| `benchmark_results` | Bir ayarın bir soruya verdiği cevap, token sayıları ve maliyeti |

- **JSONB ile sütun dengesi:** Soru, Pydantic modeliyle (`Question`) doğrulanıp bütün hâliyle
  `data` sütununa yazılıyor. Sorgularda kullanılan `split` ve `type` ise ayrı sütunlarda
  duruyor. Böylece soru formatının tek bir tanımı oluyor, o da Pydantic modeli.
- **Kısıt (`CHECK`) ile tutarlılık:** `(status = 'published') = (questions_sha256 IS NOT NULL)`.
  Yayımlanmış her veri setinin hash'i vardır, taslağın yoktur. Bu kural kodda değil
  veritabanında tutuluyor, böylece hiçbir kod yolu onu bozamıyor.
- **`ON DELETE RESTRICT`:** Kullanılan bir veri seti silinemiyor. Silinseydi sonuçlar
  sorularından kopardı ve okunamazdı.
- **`UNIQUE (run_id, case_id)`:** Bir ayar bir soruya en fazla bir cevap verebilir. Kaldığı
  yerden devam etmenin veritabanındaki karşılığı bu kısıt.

Kod: [benchmark.py (modeller)](../../backend/app/db/models/benchmark.py),
[migration](../../backend/migrations/versions/20261218_7c3e9a1f2b40_benchmark.py)

## 2. Değişmezlik (immutability) ve sürüm

`publish`, veri setini bir bütün olarak doğruluyor (kanıtlar var olan belge ve sayfaları
gösteriyor mu, id'ler benzersiz mi) ve sorularının SHA-256'sını saklıyor. Bundan sonra import
`409` döner. Değişiklik gerekiyorsa aynı adla yeni bir sürüm açılır.

Neden? Aynı veri setinin iki sonucu ancak sorular aynıysa karşılaştırılabilir. "Veri seti v2"
dendiğinde herkes aynı soruları anlamalı.

- **Kanonik JSON:** Hash, dosyanın baytlarından değil, soruların sabit biçimde yazılmış
  hâlinden (`model_dump_json`) hesaplanıyor. Boşluklar veya alanların sırası değişse bile aynı
  sorular aynı hash'i veriyor.

## 3. Hepsi ya da hiçbiri (atomik import)

JSONL'ın 2. satırı hatalıysa 1. satır da eklenmiyor. Yarım bir import, hangi soruların girdiğini
tahmin etmeyi gerektirirdi. Hata mesajı satır numarasını söylüyor. Aynı id ile gelen bir soru
var olanın yerine geçiyor. Bu da import'u **idempotent** yapıyor: aynı dosyayı iki kez göndermek
bir kez göndermekle aynı sonucu veriyor.

Kod: [benchmark.py (servis)](../../backend/app/modules/evaluation/benchmark.py)

## 4. Maliyet tahmini: ortalama değil tavan

[cost.py](../../backend/app/modules/evaluation/cost.py) bir sorunun **en fazla** ne
tutabileceğini hesaplıyor:

- Girdi: prompt + soru + her kaynak, iki sayfaya yayılan bir chunk kadar uzun. Karakter
  sayısı 3'e bölünüyor (Türkçe için temkinli bir token tahmini).
- Çıktı: model `max_output_tokens` sınırına kadar yazıyor.
- Repair varsa ikinci bir istek de gidiyor, maliyet iki katından fazla olabiliyor.
- Modelin context penceresi biliniyorsa tahmin o pencereyi geçemiyor.

Fiyat: `token × dolar / 1.000.000`. Sonuç yukarı yuvarlanıyor (`ROUND_CEILING`), en küçük
birim yüzde bir sent. Para hesabı için `float` değil **`Decimal`** kullanılıyor: `0.1 + 0.2`
float'ta `0.30000000000000004` eder, Decimal'de `0.3`.

Neden ortalama değil de tavan? Ortalama aşılabilir. Aşılabilen bir sınır da bütçe sayılmaz.
Bedeli şu: tavan genellikle gerçek maliyetin birkaç katı oluyor, bu yüzden deney gerekenden
erken durabiliyor.

## 5. `dry_run` ve `budget_usd`

- `"dry_run": true` ile istek her şeyi kontrol ediyor ve tahmini döndürüyor. Hiçbir şey
  kaydedilmiyor, hiçbir model çağrılmıyor.
- Tahmin sıfırdan büyükse (yani ücretli bir model varsa) `budget_usd` zorunlu, yoksa `422`.
- Fiyatı tanımlanmamış bir hosted model kabul edilmiyor. Maliyeti hesaplanamayan bir modelin
  bütçesi de korunamaz.
- Worker her sorudan önce şunu kontrol ediyor: `harcanan + bu sorunun tavanı > bütçe` ise soru
  başlatılmıyor ve deney `over_budget` olarak bitiyor. Böylece bütçe, sorulardan biri kendi
  tavanını aşmadıkça hiç aşılmıyor.
- Sağlayıcı token sayısını bildirmediyse (hata, zaman aşımı) soru kendi tavanı kadar
  sayılıyor. Geç düşen bir çağrı yine de faturalanmış olabilir.

**Fail-safe ilkesi:** Belirsizlik varsa, sistem güvenli tarafta (daha az harcayarak) hata
yapmalı.

## 6. Worker'da uzun iş: dilimler ve advisory lock

Bir deney saatler sürebilir, ama Celery bir görevi 60 dakika sonra durduruyor. Redis de bitmemiş
bir görevi 90 dakika sonra başka bir worker'a veriyor. Çözüm **dilimlemek (time slicing)**:

1. Görev en fazla 45 dakika soru soruyor. Her cevap ayrı bir transaction ile kaydediliyor.
2. Süre dolunca kendini yeniden kuyruğa koyuyor. Yeni dilim, cevabı olan soruları atlıyor.
3. Worker çökerse en fazla üzerinde çalıştığı soru kayboluyor.

Aynı deneyi iki worker aynı anda çalıştırmasın diye **PostgreSQL advisory lock** kullanılıyor:
`pg_try_advisory_lock(sayı)`. Bu, satır kilidi değil, uygulamanın anlamını belirlediği bir
kilit. Kilit ayrı bir bağlantıda tutuluyor, çünkü commit bağlantıyı havuza geri verince kilit
başka bir işin elinde kalırdı. Bağlantı kapanırsa (worker çökerse) kilit kendiliğinden
bırakılıyor.

**Sweep:** Her 5 dakikada bir, kuyruğa hiç ulaşmamış (`queued` ve 5 dakikadan eski) ya da
worker'ı durmuş (`running` ama uzun süredir yeni sonuç yok) deneyler yeniden kuyruğa konuyor.
Kilit, ikinci bir worker'ın aynı deneye girmesini zaten engelliyor.

**Ayrı kuyruk:** Deneyler `experiments` kuyruğunda çalışıyor. Uzun bir deney, yüklenen belgelerin
işlenmesini bekletmiyor.

Kod: [benchmark_runner.py](../../backend/app/modules/evaluation/benchmark_runner.py),
[experiment_tasks.py](../../backend/app/workers/experiment_tasks.py)

## 7. İptal ve yarış durumu (race condition)

`cancel` yalnızca `queued` veya `running` olan bir deneyi değiştiriyor:
`UPDATE ... WHERE status IN ('queued','running')`. Hiç satır değişmediyse deney zaten bitmiştir
ve `409` dönüyor. Worker da bitirirken yalnızca `running` olanı güncelliyor. Böylece aynı anda
gelen bir iptal, worker'ın "completed" yazmasıyla ezilmiyor. Durumu tek bir **koşullu UPDATE**
ile değiştirmek, önce okuyup sonra yazmaktan güvenli: arada başka biri değiştiremiyor.

## Kendin dene

Testler gerçek bir model çağırmıyor, sahte bir model kullanıyor:

```powershell
cd backend
.venv/Scripts/python -m pytest tests/unit/test_cost.py tests/integration/test_benchmark.py -v
```

Gerçek bir modelle API üzerinden deneme adımları sohbette anlatıldı ve
[datasets/README.md](../../datasets/README.md) içinde "Experiments through the API" bölümünde.
Önce mutlaka `dry_run` ile tahmini gör.

## Sorular

1. Yayımlanmış bir veri seti neden değiştirilemiyor? Bir soruyu düzeltmek gerekirse ne yaparsın?
2. Hash'i dosyanın baytlarından değil kanonik JSON'dan hesaplamanın faydası nedir?
3. Import neden "hepsi ya da hiçbiri"? Yarım bir import hangi sorunlara yol açardı?
4. Maliyet tahmininde ortalama yerine tavan kullanmanın bedeli nedir, kazancı nedir?
5. Para için neden `float` değil `Decimal` kullanılır?
6. Bütçe kontrolü neden sorudan sonra değil, önce yapılıyor?
7. Advisory lock neden ayrı bir bağlantıda tutuluyor?
8. Worker deneyin ortasında çökerse ne olur? Kaç cevap kaybolur?
9. İptal ile "completed" yazımı aynı anda olursa hangisi kazanır? Neden?
