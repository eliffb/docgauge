# Gün 15: Chunking

**Ne kurduk?** Sayfa metinleri artık aranabilir parçalara bölünüyor ve veritabanına yazılıyor. Henüz arama yok; bu, aramanın hammaddesi.

## 1. Büyük resim: RAG

Dil modeline 300 sayfalık belgeyi her soruda vermek pahalı, yavaş ve çoğu zaman imkânsızdır. Onun yerine:

1. **Retrieval (getirme):** soruyla ilgili birkaç parçayı bul.
2. **Generation (üretme):** modele yalnızca o parçaları ver, cevabı onlardan yazsın.

Bu yönteme **RAG** (retrieval-augmented generation) denir. M2 birinci adım, M3 ikinci adım. Doğru parça bulunamazsa en iyi model bile doğru cevap veremez. Bu yüzden önce retrieval'ı kurup ölçüyoruz.

## 2. Chunk nedir, boyutu neden önemli?

**Chunk**, aramanın bulup döndürdüğü metin parçasıdır.

| Parça | Sorun |
|---|---|
| Çok büyük (bütün sayfa) | İçinde on farklı konu var, hiçbirine tam benzemez. Modele gereksiz metin gider. |
| Çok küçük (tek cümle) | "Bu oran %12 arttı." Hangi oran? Bağlam kaybolur. |

Biz 1.300 karakterle başladık. En iyi değer bu mu? Bilmiyoruz; Gün 21'de ölçerek göreceğiz.

## 3. Token ve tokenizer

Modeller harf ya da kelime değil **token** okur: "şubesinde" kelimesi `şube` + `sinde` gibi parçalara ayrılabilir. Bölmeyi yapan programa **tokenizer** denir ve her modelinki farklıdır.

Planda "yaklaşık 400 token" yazıyordu. Karşılığını tahmin etmek yerine `bge-m3`'ün tokenizer'ıyla ölçtük:

| Metin | Token başına karakter |
|---|---|
| Türkçe düz yazı | 3,25 |
| İngilizce düz yazı | 4,14 |
| Türkçe tablo | 2,67 |
| Sayı tablosu | 1,70 |

400 × 3,25 ≈ **1.300 karakter**.

**Neden kodda token değil karakter sayıyoruz?** Token saymak için worker'a 17 MB'lık tokenizer dosyası eklemek gerekirdi. Kesin sayıya da ihtiyacımız yok: model 8.192 token alabiliyor, bizim en dolu parçamız bunun onda birinden kısa.

Tabloya bir daha bak: aynı metin uzunluğu Türkçede İngilizceden fazla token ediyor. Yani Türkçe belgede aynı iş daha pahalı. M4'teki Türkçe/İngilizce karşılaştırmasında bu işimize yarayacak.

## 4. Nereden kesiyoruz?

Kod: [chunker.py](../../backend/app/modules/documents/chunker.py)

1. Metin önce **bölünmez küçük parçalara** (`_Piece`) ayrılır: cümle, liste maddesi, başlık, tablo.
2. Bunlar sırayla chunk'a doldurulur. Sıradaki sığmazsa chunk kapanır.
3. Yeni bir başlık gelirse ve chunk'ta yeterince metin varsa (400 karakter) yine kapanır. Bu alt sınır olmasaydı iki satırlık her bölüm ayrı bir chunk olurdu.

Üç ayrıntı kaliteyi belirliyor:

- **Başlık altındakinden ayrılmaz.** Chunk'ın sonunda kalan başlık bir sonrakine taşınır.
- **`heading_path`:** chunk'ın hangi başlıkların altında olduğu. "Gelir 1.344 oldu" cümlesinin `2026 Raporu > İstanbul` altında olduğunu bilmek aramayı ve cevabı iyileştirir.
- **Büyük tablo:** satır aralarından bölünür, başlık satırı her parçada tekrarlanır. Yoksa ikinci parçadaki `| Ankara | 816 |` satırının ne anlattığı bilinmezdi.

## 5. Overlap (örtüşme)

Cevap iki chunk'ın sınırına denk gelirse yarısı birinde, yarısı ötekinde kalır. Bu yüzden bir chunk'ın son 200 karakterlik cümleleri sonrakinin başına da yazılır.

Bedeli: aynı cümle iki kez saklanır ve aramada iki kez çıkabilir. Yeni bölüm başlıyorsa örtüşme yapmıyoruz, çünkü konu değişmiştir.

## 6. Regex: lookbehind ve lookahead

**Regex** (düzenli ifade) metinde desen aramaktır. Cümle sonunu bulan desenimizde iki özel yapı var:

- `(?<=[.!?…])` **lookbehind**: "solumda nokta, ünlem veya soru işareti olsun". Noktayı eşleşmeye katmaz, yalnızca bakar. Böylece nokta cümlede kalır.
- `(?=[^\sa-zçğıöşü])` **lookahead**: "sağımda küçük harf olmasın". `3. çeyrek` gibi yerlerde yanlış kesmeyi azaltır.

"Dr. Ayşe" yine yanlış kesilebilir. Kabul ettik: zararı yalnızca kesim noktasının biraz kötü olması. Her kusur düzeltilmeye değmez.

## 7. Veri modeli: neden chunk'lar belgeye bağlı değil?

```
documents ──< document_indexes >── pipeline_configs
                     │
                     └──< document_chunks
```

- **`pipeline_configs`**: "bu parser, bu OCR, bu chunk boyutu". Hiç değiştirilmez, yeni ayar yeni satırdır.
- **`document_indexes`**: bir belgenin **bir ayarla** hazırlanmış hali.
- **`document_chunks`**: o hazırlığın parçaları.

Chunk'ları doğrudan belgeye bağlasaydık, 1.300 ile 600 karakteri karşılaştırmak için birini silmek gerekirdi. Şimdi ikisi yan yana durabiliyor. Projenin amacı karşılaştırma olduğu için bu kritik.

**Upsert benzeri ekleme:** iki worker aynı ayarı aynı anda kaydetmek isteyebilir. `INSERT ... ON CONFLICT DO NOTHING` ile biri ekler, diğeri hata almadan geçer, sonra ikisi de aynı satırı okur.

**Eklemediğimiz sütun:** planda `document_indexes.status` vardı. Chunk'lar job sonucuyla aynı transaction'da yazıldığı için yarım indeks hiç görünmez. Satır varsa tamdır, durum sütunu gereksizdi.

Kod: [indexes.py](../../backend/app/db/models/indexes.py)

## 8. Ayar değişince ne olur?

Chunker ayarı artık `config_hash`'in içinde. Bu yüzden önceden işlenmiş her belge `outdated` olur ve arayüzde yeniden işleme düğmesi çıkar. Chunk'lar ancak yeniden işleyince oluşur.

Bilinen eksik: yalnızca chunk boyutu değişse bile sayfalar yeniden okunuyor. Şimdilik basitliği seçtik.

## 9. Testler

[test_chunker.py](../../backend/tests/unit/test_chunker.py) içindeki `chunk()` yardımcısı **her** testte "hiçbir parça boş değil ve sınırı aşmıyor" kontrolünü de yapar. Her zaman doğru olması gereken böyle bir kurala **invariant** denir. Kuralı tek yere koyunca bütün testler onu bedavaya denetler.

Testlerden sonra gerçek bir belgede de denedik (28 sayfa, 35 tablo):

| | |
|---|---|
| Parça sayısı | 71 |
| Karakter (en az / orta / en çok) | 183 / 847 / 1.297 |
| Token (en az / orta / en çok) | 57 / 264 / 527 |
| Süre | 5 ms |

## Kendin dene

Belgeyi yeniden işledikten sonra parçalarını gör:

```powershell
docker compose exec postgres psql -U docgauge -c "SELECT chunk_index, page_start, heading_path, left(content, 60) FROM document_chunks ORDER BY document_index_id, chunk_index LIMIT 20"
```

## Sorular

1. RAG'in iki adımı nedir? Birincisi başarısız olursa ikincisi bunu düzeltebilir mi?
2. Chunk çok büyük ya da çok küçük olursa ne olur?
3. Örtüşme hangi sorunu çözer, bedeli nedir?
4. Büyük tabloyu bölerken başlık satırını neden tekrarlıyoruz?
5. Chunk'lar neden `documents` tablosuna değil `document_indexes` tablosuna bağlı?
6. `document_indexes` tablosunda neden `status` sütunu yok?
