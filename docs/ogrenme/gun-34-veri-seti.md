# Gün 34: Benchmark veri seti

Bugün projenin asıl ölçüm aracı yazıldı: [datasets/bench](../../datasets/bench). 15 belge ve
160 soru var. Bu notta bir değerlendirme veri setinin nasıl kurulduğunu ve neden böyle
kurulduğunu anlatıyorum.

## 1. dev ve test neden ayrı?

Bir ayarı (prompt, chunk boyutu, reranker) bir soru setine bakarak seçersen, o set artık
tarafsız değildir. Ayar o soruların özelliklerine uymuş olur. Buna **overfitting to the
benchmark** denir, yani benchmark'a aşırı uyum. Makine öğrenmesindeki train/validation/test
ayrımının aynısı:

- **dev:** Ayarlar burada denenir ve seçilir. İstediğin kadar bakabilirsin.
- **test:** Yalnızca son deneylerde, ayarlar dondurulduktan sonra kullanılır. Raporlanan sayı
  buradan gelir.

mini'nin 40 sorusu ile şimdiye kadar retrieval ayarları ve prompt'lar seçildi. Bu yüzden hepsi
**dev**'e gitti. test'teki 110 sorunun hepsi yeni belgelerden geliyor ve hiçbir ayar onları
görmedi.

## 2. Soru tipleri neden karışık?

Tek tip soru tek bir yeteneği ölçer. Burada beş tip var:

| Tip | Neyi zorlar |
|---|---|
| `fact` | Doğru paragrafı bulmak |
| `numeric` | Sayıyı, süreyi, tutarı doğru okumak ("otuz gün" = 30) |
| `table` | Tablo satırını bulmak: damga vergisi oranları, NIST kategori kodları |
| `multi_page` | İki farklı sayfadaki bilgiyi birleştirmek |
| `unanswerable` | Belgelerde olmayan bir şeyi "bulamadım" diye söyleyebilmek |

Cevapsız sorular (%17,5) önemli. Bir sistem her soruya bir şey uyduruyorsa, cevaplı sorularda
iyi görünür ama güvenilir değildir. Cevapsız sorular **doğru çekimserliği** ölçüyor.

Her yeni belgeden bir soru da belgenin dilinden farklı bir dilde soruldu (Türkçe belgeye
İngilizce soru). E5 deneyi (Türkçe ve İngilizce arasındaki fark) bu soruları kullanacak.

## 3. Kanıt sayfası + alıntı

Her cevaplı soruda kanıt, bir sayfa numarası ve o sayfadan birebir bir alıntı olarak tutuluyor.
Chunk id değil, çünkü chunk'lar ayarla değişir; sayfa değişmez.

Soruları yazarken küçük bir script kullandım:

1. Soruyu ve alıntıyı yazdım, sayfa numarasını yazmadım.
2. Script alıntıyı belgenin bütün sayfalarında aradı.
3. Alıntı **tek bir sayfada** bulunduysa o sayfa yazıldı. Hiç bulunamadıysa ya da birden fazla
   sayfada bulunduysa reddedildi.

İkinci kural önemli. Bir NIST belgesinde aynı cümle hem yönetici özetinde hem asıl bölümde
geçiyordu. Böyle bir alıntı hangi sayfanın doğru olduğunu söyleyemez; alıntıyı uzatarak tek
sayfaya indirdim.

Sonra `dataset check`, her alıntıyı **worker'ın okuduğu şekliyle** (OCR dahil) sayfasında
aradı. 160 sorunun hepsi geçti.

## 4. Otomatik kontrol neyi kanıtlamaz?

Bu kontrol, alıntının o sayfada var olduğunu kanıtlıyor. Şunları kanıtlamıyor:

- Beklenen cevabın kanunun en doğru okuması olduğunu,
- Sorunun belirsiz olmadığını,
- Cevapsız diye işaretlenen sorunun gerçekten hiçbir belgede cevabı olmadığını.

Bunlar için bir insanın soruları belgelerle karşılaştırması gerekiyor. Sorular bir dil modeli
tarafından yazıldığı için hepsi `draft` durumunda. Bir kişi okuyunca `verified` olacaklar.
Planın kuralı da bu: "LLM ile taslak soru üretilebilir, ama her soru elle doğrulanır ve bu
yazılır."

## 5. Değişen belgeler

mevzuat.gov.tr'deki dosyalar kanunun güncel hâli. Kanun değişince PDF de değişiyor. Veri seti
her belgenin SHA-256 özetini tuttuğu için değişen dosya `dataset download` sırasında hata
veriyor. Bu bilerek böyle: cevap değişmiş olabilir, sessizce yanlış ölçmektense durmak daha iyi.

## Kendin dene

```bash
cd backend
uv run python -m app.cli dataset download ../datasets/bench
uv run pytest tests/unit/test_dataset.py -k bench -v
```

## Sorular

1. Ayarları test setine bakarak seçersen raporladığın sayı neden iyimser olur?
2. mini'nin soruları neden test'e değil dev'e kondu?
3. Cevapsız sorular olmasaydı hangi kötü davranış ölçülemezdi?
4. Kanıt neden chunk id değil de sayfa + alıntı olarak tutuluyor?
5. Birden fazla sayfada bulunan bir alıntı neden reddedildi?
6. `dataset check`'in geçmesi soruların doğru olduğunu gösterir mi? Neyi gösterir?
7. Kaynak PDF değişince checksum hatası vermek neden iyi bir davranış?
