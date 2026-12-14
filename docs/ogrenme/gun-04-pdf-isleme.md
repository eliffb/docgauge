# Gün 4: PDF işleme

**Ne kurduk?** PDF'i sayfa sayfa metne çeviren, sorunlu dosyalarda ne olduğunu açıkça söyleyen bir parser.

## 1. PDF aslında nedir?

PDF "metin dosyası" değil, **çizim talimatlarıdır**: "şu harfi şu koordinata koy". Paragraf, tablo ve okuma sırası çoğu zaman dosyada yazmaz, konumlardan tahmin edilir. Belge yapay zekâsının zor olmasının temel nedeni budur.

Üç tür sayfayla karşılaşırız:

| Sayfa | İçinde | Bizde |
|---|---|---|
| Dijital | Gerçek harfler | `native` |
| Taranmış | Yalnızca fotoğraf | `none`, ileride OCR ile `ocr` |
| Boş | Hiçbir şey | `none` |

**OCR** (Optical Character Recognition): Görüntüdeki yazıyı metne çevirmek. Sprint 2'de ekleyeceğiz.

## 2. Parser ve pypdfium2

**Parser**, ham dosyayı anlamlı veriye çeviren koddur. Kullandığımız **PDFium**, Chrome'un PDF'leri göstermek için kullandığı C++ kütüphanesidir. `pypdfium2` onu Python'dan çağırmamızı sağlar.

`DocumentParser` yine bir interface'tir. Sprint 2'de Docling'i ikinci parser olarak ekleyip M4'te ikisini karşılaştıracağız.

Kod: [pdfium.py](../../backend/app/modules/documents/parsers/pdfium.py)

## 3. Generator ve `yield`

`parse` bütün sayfaları liste olarak döndürmek yerine `yield` ile tek tek verir. Faydası: worker her sayfadan sonra araya girip "hâlâ çalışıyorum" diyebilir (Gün 5).

Tuzak: generator, üzerinde dönülmeye başlanana kadar **hiç çalışmaz**. `parser.parse(path)` yazmak dosyayı açmaz.

## 4. Metin temizliği ve Unicode

PDF'ten gelen metin kirlidir:

- **NUL karakteri (`\x00`):** PostgreSQL metinde kabul etmez, temizlemezsek kayıt hata verir.
- **Satır sonu tiresi:** PDFium bunu özel bir karakterle işaretler, biz normal `-` yaparız.
- **Unicode normalizasyonu:** `ş` iki şekilde yazılabilir: tek karakter (`ş`) veya `s` + ayrı bir kuyruk işareti. Ekranda aynı görünür ama bilgisayar için **eşit değildir**, arama sonuç bulamaz. **NFC** ikisini de tek karaktere çevirir. Türkçe belgelerde bu çok önemlidir.

## 5. Kalıcı hata ve geçici hata

| | Örnek | Ne yapılır |
|---|---|---|
| **Kalıcı** | Şifreli veya bozuk PDF | Tekrar deneme, kullanıcıya nedenini söyle |
| **Geçici** | Veritabanı bağlantısı koptu | Bekle, tekrar dene |

Bozuk bir PDF'i yüz kez denemek onu düzeltmez. Bu yüzden `ParseError` ayrı bir hata türüdür ve bir kod taşır: `pdf_encrypted`, `pdf_corrupted`, `pdf_too_many_pages`.

Kayıp dosya ise bilerek `ParseError` değildir: sorun kullanıcının PDF'inde değil, bizim tarafımızdadır. Kullanıcıya "dosyan bozuk" demek yanlış olurdu.

## 6. Kaynak sınırları

Küçük bir PDF bile on binlerce sayfa içerebilir veya işlemciyi dakikalarca meşgul edebilir. Bu yüzden 500 sayfa ve 15 dakika sınırı var. Dışarıdan gelen her dosya potansiyel saldırı sayılır.

## 7. Thread ve process

- **Thread:** Aynı process içinde, aynı belleği paylaşan iş kolları.
- **Process:** Kendi belleği olan ayrı program.

PDFium **thread-safe değildir**: iki thread aynı anda kullanırsa çökebilir. Worker'da her iş ayrı process'te çalıştığı için sorun yaşamayız. Bir process çökerse diğerleri de etkilenmez.

## 8. Config hash

Aynı PDF farklı parser ile farklı metin verir. Sonucun hangi ayarla üretildiğini bilmek için ayarları JSON'a çevirip özetini (hash) saklarız. Anahtarları sıralarız, yoksa aynı ayar farklı hash üretebilir.

**Kural:** Parser'ın çıktısını değiştiren her düzeltmede `version` artırılır.

Kod: [config.py](../../backend/app/modules/documents/config.py)

## 9. Test verisini kodla üretmek

Testlerdeki PDF'ler repoda dosya olarak durmuyor, [pdfs.py](../../backend/tests/pdfs.py) onları o anda üretiyor: Türkçe, boş sayfalı, taranmış, şifreli, bozuk. Her testin ne denediği kodda açıkça görünür.

## Kendini sına

1. Taranmış PDF'ten neden metin çıkmaz?
2. Ekranda aynı görünen iki `ş` neden eşit olmayabilir? Aramaya etkisi nedir?
3. Şifreli PDF'i neden tekrar denemiyoruz?
4. `parser.parse(path)` satırı tek başına neden hata vermez, dosya olmasa bile?
5. Parser'daki bir hatayı düzelttin ama `version` aynı kaldı. Ne sorun çıkar?
