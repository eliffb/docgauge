# Gün 8: OCR

**Ne kurduk?** Taranmış PDF'lerin metnini okuyan adımı. Önceden taranmış sayfa boş görünüyordu, artık Türkçe metni çıkıyor.

## 1. OCR nedir?

**OCR** (Optical Character Recognition), görüntüdeki harfleri metne çevirir. Taranmış PDF'te harf yoktur, yalnızca bir fotoğraf vardır. Kopyalamaya çalıştığında metin seçilemiyorsa OCR gerekir.

Biz **Tesseract** kullanıyoruz: açık kaynak, CPU'da çalışır, belge dışarı gönderilmez. `tur+eng` iki dilin modelini birlikte kullanır. Türkçe paket olmasa `ş`, `ğ`, `ı` yanlış okunurdu.

Neden bunu seçtik: [ADR 4](../adr/0004-tesseract-ocr.md)

## 2. Her sayfaya neden uygulamıyoruz?

OCR **tahmin** eder: `1` ile `l`, `0` ile `O` karışabilir. PDF'in içindeki metin ise kesindir ve okunması milisaniyeler sürer. OCR yoğun bir sayfada yaklaşık 1,8 saniye aldı.

| Sayfa | Ne yapılır |
|---|---|
| Yeterli metin var | Olduğu gibi alınır (`native`) |
| Hiç metin yok | OCR (`ocr`), metin çıkmazsa `none` |
| 20 karakterden az ve görüntü var | OCR; hangisi daha uzunsa o alınır |
| 20 karakterden az, görüntü yok | Kısa bir başlık sayfasıdır, dokunulmaz |

Üçüncü satır sinsi bir durumu yakalar: taranmış sayfaya sonradan basılmış `17` gibi bir sayfa numarası. "Metin var mı?" diye bakan basit bir kontrol bu sayfayı dolu sanırdı.

Buna **heuristic** denir: kesin olmayan ama pratikte işe yarayan kural. Eşiği (20) M4'te ölçümle gözden geçirebiliriz.

Metnin nereden geldiğini (`extraction_method`) saklıyoruz. İleride yanlış bir cevabın sebebi OCR hatası mı, bakıp anlayabileceğiz. Buna **provenance** (köken bilgisi) denir.

Kod: [pdfium.py](../../backend/app/modules/documents/parsers/pdfium.py)

## 3. DPI ve render

PDF sayfası ölçeksizdir; OCR ise piksel ister. Sayfayı piksele çevirmeye **render** (rasterization) denir. **DPI**, inç başına piksel sayısıdır. Tesseract için yaygın öneri 300'dür: düşükse harfler bulanık kalır, yüksekse yavaşlar.

PDF birimi **point**'tir, 1 inç = 72 point. Bu yüzden ölçek `300 / 72`. A4 sayfa 2481 × 3508 piksel olur.

Gri tonlama yeterli: piksel başına 3 yerine 1 bayt.

## 4. Kaynak tüketme saldırısı

Birkaç kilobaytlık bir PDF, "sayfam 200 × 200 inç" diyebilir. 300 DPI'da bu 3,6 milyar piksel, yani 3,6 GB bellektir ve worker'ı çökertir. Küçük girdinin dev çıktıya açılmasına **decompression bomb** denir.

Önlem: 40 milyon pikseli aşan sayfa küçültülerek render edilir.

Genel kural: kullanıcıdan gelen dosyanın yalnızca boyutunu değil, **açıldığında ne kadar yer kaplayacağını** da sınırla.

## 5. Başka bir programı çalıştırmak: subprocess

Tesseract bir Python kütüphanesi değil, ayrı bir programdır. Görüntüyü **stdin** (standart girdi) ile veririz, metni **stdout**'tan alırız. Diske geçici dosya yazılmaz.

- **İzolasyon:** Tesseract çökerse worker çökmez.
- **Timeout:** 60 saniyede bitmeyen sayfa durdurulur, boş kalır ve loglanır.
- **Güvenlik:** Komut liste olarak verilir, shell kullanılmaz. Böylece **command injection** mümkün olmaz.
- **`OMP_THREAD_LIMIT=1`:** Her Tesseract tek çekirdek kullanır. Yoksa paralel worker'lar aynı çekirdekler için yarışırdı.

Kod: [ocr.py](../../backend/app/modules/documents/parsers/ocr.py)

## 6. Süreler birbirine bağlıdır

Lease yalnızca sayfa **aralarında** yenilenir. Bir sayfa lease'ten uzun sürseydi sweeper "worker öldü" sanıp işi başkasına verirdi. Bu yüzden sıralama önemli:

```
sayfa sınırı (60 sn) < lease (120 sn)
görev sınırı (60 dk) < visibility_timeout (90 dk)
```

Görev sınırı eskiden 15 dakikaydı. Ölçünce gördük: 500 sayfa × 1,8 sn = 15 dakika. Yani sınırda bir taranmış belge üç kez denenip başarısız olacaktı. **Ayarı tahminle değil ölçümle seç.**

## 7. Fake ile test

Windows'ta Tesseract kurulu değil ve her unit testte 2 saniye beklemek istemeyiz. Parser bu yüzden `OcrEngine` arayüzünü ister; testte ona `FakeOcr` veririz. Fake, gelen görüntüleri saklar; "boş sayfa için OCR çağrılmadı" diye kontrol edebiliriz.

Fake, gerçek Tesseract'ın çalıştığını kanıtlamaz. Onu e2e testi yapar: Türkçe bir tarama yükler, `yıllık` ve `şubesinde` kelimelerinin doğru okunduğuna bakar.

## Sınırlar

Testteki tarama bilgisayarda üretildi ve tertemiz. Eğik, gürültülü veya tablolu gerçek taramalarda kaliteyi henüz ölçmedik.

## Kendini sına

1. Bütün sayfalara OCR uygulamak neden hem yavaş hem daha hatalı olur?
2. Üzerinde yalnızca `17` yazan taranmış sayfayı nasıl fark ediyoruz?
3. Dosya boyutu sınırı varken piksel sınırı neden gerekli?
4. Sayfa süresi lease'ten uzun olsaydı ne olurdu?
5. Unit testler FakeOcr ile geçiyor. Bu neyi kanıtlamaz?

## Mülakat cümlesi

> "OCR'ı yalnızca gereken sayfalarda, süre ve piksel sınırıyla çalıştırdım. Sayfa süresini ölçünce görev zaman sınırımın 500 sayfalık taramalara yetmediğini gördüm ve canlıya çıkmadan düzelttim."
