# Gün 17: Hibrit arama

**Ne kurduk?** Soru yazınca en uygun metin parçalarını sayfa numarasıyla bulan arama API'si. Ekranı Gün 19'da gelecek.

## 1. İki farklı arama

| | **Dense** (anlam) | **Sparse** (kelime) |
|---|---|---|
| Nasıl? | Soru ve parça vektörlerinin yakınlığı | Ortak kelimeler |
| Güçlü olduğu yer | Farklı sözcükler, farklı dil | Kod, isim, sayı: `I6`, `XR-200` |
| Zayıf olduğu yer | Tam kod ve isimler | "tatil" yazınca "izin"i bulamaz |

**Hibrit arama** ikisini de çalıştırıp sonuçları birleştirir.

İsimler vektörlerden gelir. Dense vektörde 1.024 sayının hepsi doludur. Sparse'ta dildeki her kelime bir boyuttur ve neredeyse hepsi sıfırdır.

## 2. Full-text search

PostgreSQL metni aramadan önce işler:

1. **Token'lara ayırır:** kelimelere böler.
2. **Stop word'leri atar:** "ve", "bir", "için" gibi her yerde geçen kelimeler.
3. **Stemming yapar (kök bulma):** `maliyeti`, `maliyetler`, `maliyetlerin` → `maliyet`.

Sonuç `tsvector` tipinde saklanır. Soru da **aynı adımlardan** geçmek zorundadır, yoksa kökler tutmaz. Bu yüzden ikisi tek dosyada: [full_text.py](../../backend/app/db/full_text.py)

Türkçe eklemeli bir dil olduğu için kök bulma İngilizceden daha önemlidir.

## 3. Türkçe I tuzağı

Çoğu yazılım `I` harfini küçültünce `i` yapar. Türkçede doğrusu `ı`:

```
PostgreSQL:   IŞIK → işik      ışık → ışık      eşleşmez!
```

Yani büyük harfli Türkçe başlıklar aramada görünmezdi ve **hiçbir hata çıkmazdı**. Çözümümüz:

1. Önce `I → ı`, `İ → i` çevir.
2. Kökü bul (kök bulucunun gerçek harflere ihtiyacı var).
3. Sonra `ş → s`, `ı → i` gibi sadeleştir. Böylece `sube` yazan da `şube`yi bulur.

Sıra önemli: 3. adımı önce yapsaydık kök bulucu Türkçe ekleri tanıyamazdı.

## 4. Belgenin dili

Türkçe ve İngilizce için ayrı kök bulucu var. Dili, en sık geçen görev kelimelerini sayarak buluyoruz: "ve, bir, için" mi çok, "the, of, and" mi? Yapay zekâ gerekmedi.

Kod: [language.py](../../backend/app/modules/documents/language.py)

## 5. Reciprocal Rank Fusion (RRF)

İki aramanın puanları karşılaştırılamaz: biri 0,62 diğeri 0,0004 gibi, ölçekleri farklı. RRF puana değil **sıraya** bakar:

```
puan = 1 / (60 + dense sırası) + 1 / (60 + sparse sırası)
```

Örnek: dense'te 2., sparse'ta 1. olan parça 1/62 + 1/61 = 0,0325. Dense'te 1. olup sparse'ta hiç olmayan 1/61 = 0,0164. İki aramanın da beğendiği parça öne geçer.

Kod on satır: [fusion.py](../../backend/app/modules/retrieval/fusion.py). Testindeki değerler elle hesaplandı.

## 6. Yetki sorgunun içinde

Yanlış yöntem: en iyi 30 parçayı bul, sonra kullanıcının göremeyeceklerini çıkar. İki sorunu var:

- Filtreyi bir yerde unutursan başkasının belgesi sızar.
- 30 sonucun 28'i başkasınınsa kullanıcıya 2 sonuç kalır.

Bizde workspace filtresi sıralamayla aynı SQL'de. Başkasının belge ID'sini gönderen kişi, o ID hiç yokmuş gibi cevap alır.

Kod: [search.py](../../backend/app/db/repositories/search.py)

## 7. Ne zaman hata vermeli?

Model kapalıysa sessizce yalnızca kelime aramasına dönebilirdik. Yapmadık: kullanıcı sonuçların neden kötüleştiğini bilemezdi. API `503` döndürüyor.

Docling'de ise tersini yapmıştık (okunamayan sayfada pdfium'a dönüş). Fark: orada alternatif hiç metin olmamasıydı ve durum loglanıyordu. Doğru karar duruma göre değişir.

Bir fark daha: worker bağlantı hatasında 30 saniye bekleyip tekrar dener, API denemez. Worker'ı kimse beklemiyor, aramayı bir insan bekliyor.

## 8. İlk ölçüm: beklemediğimiz sonuç

28 sayfalık belgede 14 soru sorduk:

| | İlk 5'te bulma | MRR |
|---|---|---|
| Dense | 14/14 | 0,95 |
| Sparse | 12/14 | 0,72 |
| Hibrit | 13/14 | 0,86 |

**MRR (mean reciprocal rank):** doğru sonuç 1. sıradaysa 1, 2. sıradaysa 1/2, 3. sıradaysa 1/3 puan; ortalaması alınır. 1'e yakın olması iyidir.

Hibrit, dense'ten **kötü** çıktı. "Replay modları nelerdir?" sorusunda kelime araması yanıldı, çünkü "replay" belgenin her yerinde geçiyor.

**IDF (inverse document frequency)** tam bunun içindir: nadir kelimeye çok, her yerde geçene az ağırlık verir. **BM25** bunu kullanan ünlü sıralama formülüdür; PostgreSQL'in `ts_rank_cd` fonksiyonunda IDF yoktur. "Demek ki sorun bu" deyip BM25'i denedik. Hibrit iyileşmedi. Tahmin mantıklıydı ama ölçüm desteklemedi.

Peki dense'i varsayılan yapalım mı? Hayır, henüz değil:

- 14 soru çok az; bir soru bile tabloyu değiştirir.
- Soruları belgeyi görmüş biri yazdı, hepsi tek belgeden.
- Bu sorularda kod ve isim araması az.

Karar Gün 21'de 40 soruyla verilecek.

## 9. Tesadüfen bulunan hata

Aynı denemeyi iki kez çalıştırınca sonuçlar farklı çıktı. Eşit puanlı parçalar rastgele ID'ye göre sıralanıyordu ve ID'ler her işlemede yenileniyor. Artık eşitlikte belgedeki sıra geçerli.

Aynı girdiye aynı çıktıyı vermeye **determinizm** denir. Ölçüm yapan bir projede şarttır: sonuç kendiliğinden oynuyorsa neyin iyileştirdiğini bilemezsin.

## Kendin dene

http://127.0.0.1:8000/docs adresinde `POST /workspaces/{workspace_id}/search`. `mode` alanını `dense`, `sparse` ve `hybrid` yapıp sonuçları karşılaştır.

## Sorular

1. Dense ve sparse arama hangi sorularda birbirini tamamlar? Birer örnek ver.
2. `IŞIK` neden bulunamıyordu? Sadeleştirmeyi neden kök bulmadan sonra yapıyoruz?
3. RRF neden puan yerine sıra kullanıyor?
4. Yetki filtresi neden sonradan değil sorgunun içinde uygulanıyor?
5. IDF nedir? Bizim BM25 denememiz neden bir şeyi kanıtlamaya yetmiyor?
6. Doğru sonuç bir soruda 1., diğerinde 4. sıradaysa MRR kaçtır?
