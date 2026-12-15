# Gün 16: Embedding

**Ne kurduk?** Her parça artık anlamını temsil eden 1.024 sayıyla birlikte kaydediliyor. Bu sayıları üreten model ayrı bir serviste çalışıyor. Yarın bunlarla arama yapacağız.

## 1. Embedding nedir?

**Embedding**, bir metnin anlamını temsil eden sayı listesidir (**vektör**). Model, anlamca yakın metinlere yakın vektörler verir:

```
"Tatil hakkım kaç gün?"                        → [0.02, -0.11, ...]
"Yılda yirmi gün ücretli izin kullanılabilir"  → [0.03, -0.09, ...]   yakın
"Garanti iki yıl geçerlidir"                   → [-0.08, 0.05, ...]   uzak
```

İlk iki cümlede ortak kelime yok, yine de yakınlar. Kelime arayan bir sistem bunu bulamazdı.

Tek tek sayıların insan için anlamı yoktur. Yalnızca vektörler arasındaki **yakınlık** anlamlıdır.

## 2. Yakınlık nasıl ölçülür?

**Cosine similarity**, iki vektörün aynı yöne bakıp bakmadığını ölçer: 1 aynı yön, 0 ilgisiz.

Bizim servis bütün vektörleri 1 uzunluğunda döndürür (**normalizasyon**). O zaman cosine, sayıları karşılıklı çarpıp toplamaya (**dot product**) eşit olur ve hesap kolaylaşır.

## 3. Neden bge-m3?

- Türkçe ve İngilizceyi **aynı uzayda** temsil eder. Testimizde İngilizce soru Türkçe cevabı buldu, Türkçe soru da İngilizce cevabı.
- Lisansı MIT.
- Kendi makinemizde çalışır, belge dışarı gitmez.

Türkçede gerçekten yeterli mi? Gün 21'de ölçeceğiz.

Test: [test_real_model.py](../../inference/tests/test_real_model.py)

## 4. Neden ayrı bir servis?

Modele iki yerde ihtiyaç var: worker belgeleri, API soruları çevirecek. İkisine de PyTorch koysaydık iki dev imajımız olur ve model belleğe birkaç kez yüklenirdi.

```
worker ──┐
         ├── HTTP ──> inference (model bellekte bir kez)
API ─────┘
```

Modüler monolitten vazgeçmedik. İş mantığı hâlâ tek yerde. Yalnızca **çok farklı kaynak isteyen** parçayı ayırdık. Servis bölmenin iyi sebebi budur, "modern görünmesi" değil.

Karar: [ADR 7](../adr/0007-inference-service.md)

## 5. En tehlikeli hata: sessiz olan

İki farklı modelin vektörleri aynı görünür: ikisi de 1.024 sayı. Karışırlarsa hiçbir hata çıkmaz, arama yalnızca saçma sonuç verir. Bunu bulmak günler alabilir.

Önlemler:

1. Model **ad + commit** ile seçiliyor: `BAAI/bge-m3@5617a9f...`. "En son sürüm" demek, bir gün habersiz değişmesi demektir. Buna **pinning** (sabitleme) denir.
2. Servis her cevapta model kimliğini söylüyor; istemci farklıysa **hata veriyor**.
3. Kimlik `config_hash`'in içinde. Model değişirse belgeler `outdated` olur.

İlke: sessizce yanlış çalışmaktansa gürültüyle dur.

Kod: [inference.py](../../backend/app/modules/providers/inference.py)

## 6. pgvector

PostgreSQL'e `vector` tipini ve yakınlık aramasını ekleyen eklentidir. Migration'da `CREATE EXTENSION vector` ile açtık. Alembic bunu kendisi üretmez, elle yazdık.

- **Neden ayrı vektör veritabanı değil?** Vektör, parça ve yetki bilgisi aynı veritabanında. Belge silinince vektörleri de aynı transaction'da silinir.
- **Neden tablo adında 1024 var?** Sütunun boyutu sabittir. Başka boyutlu model için ayrı tablo açılır.
- **Neden vektör indeksi yok?** Vektör indeksleri (HNSW gibi) hızlıdır ama **yaklaşıktır**, bazen doğru sonucu kaçırır. Birkaç bin satırı tek tek karşılaştırmak zaten milisaniyeler sürer.

## 7. Ölçmeden optimize etme

"Toplu göndermek (**batch**) hızlandırır" yaygın bir bilgidir. Ölçtük (71 parça):

| | Süre |
|---|---|
| Tek tek | 45 sn |
| Sekizerli | 70 sn |

CPU'da **yavaşlattı**. Batch içindeki kısa metinler en uzunun boyuna kadar doldurulur (**padding**) ve o boşluklar da hesaplanır. GPU binlerce işlemi paralel yaptığı için bunu telafi eder, CPU edemez.

Öğrendiğimiz diğer şeyler:

- 16 thread, 8 thread'den yavaş çıktı. Gerçek çekirdek sayısı 8; fazlası birbirini bekliyor.
- **Quantization** (sayıları 32 bit yerine 8 bit tutmak) 2,4 kat hızlandırdı ama vektörleri değiştirdi. Aramayı bozup bozmadığını ölçemeden kullanmadık.

## 8. Gecikme ve verim

İki ayrı hedef var:

- **Throughput (verim):** saniyede kaç parça?
- **Latency (gecikme):** tek bir istek ne kadar bekler?

Model aynı anda tek iş yapıyor. Worker 32 parçalık istek gönderseydi, o sırada arama yapan kullanıcı yarım dakikaya yakın beklerdi. İstek başına 4 parça gönderiyoruz: toplam süre aynı, arama en fazla 2,3 saniye bekliyor.

## 9. Kısa kesinti, uzun kesinti

Embedding, OCR'dan **sonra** gelir. Servis 10 saniye kapandı diye job'ı baştan başlatmak dakikalarca OCR'ı çöpe atar. Bu yüzden iki katman var:

1. İstemci 1, 2, 4, 8, 15 saniye bekleyerek aynı isteği tekrarlar (yaklaşık 30 saniye).
2. Yine olmazsa job'ın normal tekrar mekanizması çalışır. Üç denemeden sonra `embedding_unavailable`.

Bağlantı hatası tekrar denenir ama **timeout denenmez**: cevap veremeyen servise bir iş daha yüklemek durumu kötüleştirir.

Denedik: iş sürerken servisi yeniden başlattık, belge yine ilk denemede `ready` oldu.

## 10. Model nerede duruyor?

2,3 GB'lık dosyayı imaja koymadık, **volume**'a koyduk. Volume, container silinse de kalan disk alanıdır. Model ilk açılışta bir kez iner.

Tuzak: dosyalar diskte olsa bile kütüphane her açılışta Hugging Face'e soruyordu ve internet yokken açılış 79 saniye sürüyordu. Önce "yalnızca diske bak" deyip bulamazsa indirince 7 saniyeye indi.

**Healthcheck:** servis modeli yükleyene kadar hiçbir isteğe cevap vermez. Docker da worker'ı ancak `inference` sağlıklı olunca başlatır.

## 11. Testte sahte model

Uçtan uca testler her seferinde 2,3 GB indirmesin diye `fake` model var: ortak kelimesi olan metinlere yakın vektör verir, anında çalışır. Gerçek modeli ise ayrı bir CI işi, yalnızca ilgili dosyalar değişince dener.

## Sorular

1. Ortak kelimesi olmayan iki cümlenin vektörleri neden yakın olabilir?
2. İki modelin vektörleri karışırsa ne olur? Bunu hangi üç önlem engelliyor?
3. Batch neden GPU'da hızlandırır ama bizim CPU'muzda yavaşlattı?
4. Throughput ile latency farkı nedir? İstek başına neden 32 değil 4 parça gönderiyoruz?
5. Neden bağlantı hatasında tekrar deniyor, timeout'ta denemiyoruz?
6. Modeli neden imaja değil volume'a koyduk?
