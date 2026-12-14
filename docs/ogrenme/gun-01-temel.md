# Gün 1: Temel

**Ne kurduk?** Çalışan ama henüz iş yapmayan bir sistem: bir API, bir veritabanı, bir Redis ve bunları her değişiklikte kontrol eden otomatik testler.

## 1. Backend ve API

**API**, programların birbiriyle konuşma sözleşmesidir. Tarayıcı `GET /api/v1/health/live` isteği gönderir, sunucu bir cevap ve bir **durum kodu** döndürür.

| Kod | Anlamı |
|---|---|
| 200 | Başarılı |
| 401 | Kim olduğunu bilmiyorum |
| 404 | Böyle bir şey yok |
| 503 | Şu an hizmet veremiyorum |

- **Endpoint:** API'nin tek bir adresi, örneğin `/health/live`.
- **FastAPI:** Python'da API yazmak için kullandığımız framework. `/docs` sayfasını koddan kendisi üretir.
- **Uvicorn:** FastAPI uygulamasını çalıştıran sunucu. FastAPI "ne cevap verilecek" kısmıdır, Uvicorn ağdan isteği alan kısımdır.
- **Pydantic:** Verinin beklenen biçimde olduğunu kontrol eder. Cevabın alanlarını `ReadyResponse` gibi sınıflarla tanımlarız.

Kod: [main.py](../../backend/app/main.py), [health.py](../../backend/app/api/v1/health.py)

## 2. Docker

**Sorun:** "Benim bilgisayarımda çalışıyordu."

- **Image:** Uygulama ve ihtiyaç duyduğu her şeyin paketi. Tarif gibi düşün.
- **Container:** Image'ın çalışan hali. Tariften yapılmış yemek.
- **Dockerfile:** Image'ın nasıl yapılacağını yazan dosya.
- **Volume:** Container silinse de kalan veri alanı. Veritabanı dosyaları burada durur.
- **Docker Compose:** Birden fazla container'ı tek dosyada tanımlayıp tek komutla açar.

**Port eşleme:** `127.0.0.1:5432:5432`, bilgisayarındaki 5432 portunu container'ın 5432 portuna bağlar. Baştaki `127.0.0.1` önemlidir: veritabanına yalnızca senin bilgisayarın erişir, aynı ağdaki başkaları erişemez.

**Adres tuzağı:** Windows'tan veritabanına `127.0.0.1` ile, başka bir container'dan ise servis adıyla (`postgres`) ulaşılır. Container içindeki `127.0.0.1`, container'ın kendisidir.

Kod: [docker-compose.yml](../../docker-compose.yml), [Dockerfile](../../backend/Dockerfile)

## 3. PostgreSQL, pgvector ve Redis

- **PostgreSQL:** Kalıcı verileri tablolarda tutan ilişkisel veritabanı.
- **pgvector:** PostgreSQL'e vektör araması ekleyen eklenti. Metinlerin anlam benzerliğini ararken kullanacağız.
- **Redis:** Veriyi bellekte tutan çok hızlı bir depo. Bizde, arka planda yapılacak işlerin **kuyruğu** olacak.

## 4. Ortam değişkenleri ve secret'lar

Veritabanı adresi bilgisayardan bilgisayara değişir, şifreler ise kodda durmamalıdır. Bu yüzden ayarları kodun dışından, **ortam değişkenlerinden** okuruz.

- `.env`: senin gerçek değerlerin. Git'e girmez.
- `.env.example`: hangi ayarların gerektiğini gösteren örnek. Git'e girer.

**Fail fast (erken hata ver):** Zorunlu bir ayar eksikse uygulama hiç açılmaz. Saatler sonra anlaşılmaz bir hata almaktan iyidir.

Kod: [config.py](../../backend/app/config.py)

## 5. Health check: live ve ready

| | Soru | Hayır ise |
|---|---|---|
| **Liveness** | Program ayakta mı? | Yeniden başlat |
| **Readiness** | İstek kabul edebilir mi? | İstek gönderme, bekle |

Neden iki tane? Redis kapanınca API'yi yeniden başlatmak bir işe yaramaz, sorun API'de değildir. Denediğimizde `ready` 503, `live` 200 döndü.

## 6. Bağımlılık yönetimi: uv

- `pyproject.toml`: "FastAPI istiyorum" dediğimiz yer.
- `uv.lock`: kurulan her paketin **tam** sürümü. Herkes birebir aynı sürümleri kurar.
- `.venv`: bu projeye özel paket klasörü. Projeler birbirinin paketlerini bozmaz.

## 7. Kalite araçları ve CI

- **Ruff:** Kod biçimini ve sık yapılan hataları denetler (lint).
- **mypy:** Tipleri denetler. Sayı bekleyen yere metin verirsen program çalışmadan söyler.
- **pytest:** Testleri çalıştırır.
- **Unit test:** Tek parçayı tek başına dener, hızlıdır.
- **Integration test:** Parçaları birlikte, gerçek PostgreSQL ve Redis ile dener.
- **CI (Continuous Integration):** Her push'ta GitHub'ın temiz bir makinede bu kontrollerin hepsini çalıştırması.

Kod: [ci.yml](../../.github/workflows/ci.yml)

## Kendini sına

1. Image ile container arasındaki fark nedir?
2. Container içindeki API, veritabanına neden `127.0.0.1` ile ulaşamaz?
3. Redis kapandığında `/live` neden 200 dönmeye devam etmeli?
4. `uv.lock` olmasaydı ne gibi bir sorun yaşanabilirdi?
5. `.env` neden Git'e girmez, `.env.example` neden girer?
