# Gün 13: Docling

**Ne kurduk?** Tabloları ve başlıkları anlayan ikinci bir parser. Ayarla seçiliyor, varsayılan hâlâ pdfium.

## 1. Sorun: PDF'te tablo yoktur

PDF "şu koordinata şu harfi çiz" der. Tablo kavramı yoktur. pdfium şunu döndürebilir:

```
Şube 2025 2026 İstanbul 1.200 1.344 Ankara 800 816
```

"Ankara'nın 2026 geliri ne?" sorusunda model yanlış sayıyı seçebilir. Docling ise:

```
| Şube     | 2025  | 2026  |
|----------|-------|-------|
| İstanbul | 1.200 | 1.344 |
| Ankara   | 800   | 816   |
```

**Docling** iki yapay zekâ modeli kullanır: **layout** modeli sayfadaki bölgeleri bulur (başlık, paragraf, tablo), **TableFormer** tablonun satır ve sütunlarını çıkarır.

## 2. Ortak arayüz işe yaradı

Gün 4'te `DocumentParser` arayüzünü tanımlamıştık. Docling ona uyduğu için lease, retry ve kaydetme kodu neredeyse hiç değişmedi. Buna **strategy pattern** denir: aynı işi yapan, değiştirilebilir parçalar.

Kod: [docling.py](../../backend/app/modules/documents/parsers/docling.py)

## 3. Neden varsayılan değil?

| | pdfium | Docling |
|---|---|---|
| Worker imajı | 0,6 GB | 4,2 GB |
| Bellek | Az | Process başına yaklaşık 2 GB |
| Tablo | Dağınık | Markdown |

Daha iyi yapı daha iyi **cevap** verir mi? Henüz bilmiyoruz. M4'te ölçeceğiz. Karar: [ADR 6](../adr/0006-docling-optional.md)

## 4. Bağımlılık çakışması

Docling `typer<0.28` istiyor, bizde `>=0.29` yazıyordu. Çözüm bizim alt sınırı gevşetmekti, çünkü yeni sürümün hiçbir özelliğini kullanmıyorduk.

Ders: `uv add` alt sınıra **bugünkü sürümü** yazar. Bu "en az bu gerekli" demek değildir.

**Optional dependency (extra):** Docling yalnızca `--extra docling` ile kurulur. Kullanmayan indirmez.

## 5. Docker imajını küçültmek

İlk imaj 5,8 GB'tı. `docker history` ile katmanlara bakınca paket indirme önbelleğinin de imajda kaldığı görüldü. `UV_NO_CACHE=1` ile 4,2 GB'a indi. PyTorch'un GPU'lu değil CPU sürümünü seçmek de birkaç GB kazandırdı.

Modeller imajın **içinde**. Çalışırken indirilseydi, o an internet veya karşı sunucu yoksa işler dururdu.

## 6. Graceful degradation

Docling bir sayfada başarısız olursa belge `failed` olmaz; o sayfa pdfium ile okunur ve loglanır. Sistem kaliteyi biraz düşürür ama çalışmaya devam eder.

## 7. Sayfa sayfa çalışmanın bedeli

Bütün belgeyi tek seferde verseydik sayfalar arasında lease yenileyemezdik. Sayfa sayfa verince lease ve doğru sayfa numarası garanti. Bedeli: iki sayfaya bölünen tablo, iki ayrı tablo olur.

## 8. Gerçek kullanım iki eksik gösterdi

28 sayfalık gerçek bir belge denendiğinde:

**"Takıldı" sanıldı.** Sistem çalışıyordu ama 75 saniye boyunca yalnızca "Processing…" yazıyordu. Kullanıcı için geri bildirim vermeyen sistem ile bozuk sistem aynıdır. Artık worker, lease'i yenilediği **aynı sorguda** ilerlemeyi de yazıyor: "12 of 28 pages". Saniyede en fazla bir kez yazılıyor, yoksa hızlı parser her sayfada veritabanını meşgul ederdi.

**Tablo ham Markdown görünüyordu.** Artık gerçek tablo çiziliyor. "Show source" ise aramanın ve modelin göreceği asıl metni gösteriyor.

Belgeyi başkası yazmış olabilir, bu yüzden içerik **güvenilmez girdidir**:
- HTML çalıştırılmaz: `<script>` yalnızca yazı olarak kalır veya hiç görünmez.
- Resim yüklenmez: `![](https://saldirgan.com/a.png)` senin ne zaman, hangi adresten okuduğunu karşı tarafa söylerdi. Buna **tracking pixel** denir.
- Bağlantılar tıklanamaz, yazısı kalır.

M3'te bu daha da önemli olacak: modelin cevabı da güvenilmez metindir.

Kod: [markdown.tsx](../../frontend/src/components/markdown.tsx), `_report` [processor.py](../../backend/app/modules/documents/processor.py)

## Kendini sına

1. PDF'ten tablo çıkarmak neden zor?
2. Docling'i eklerken worker kodu neden az değişti?
3. Model dosyaları neden imajın içinde?
4. İlerlemeyi neden her sayfada değil, saniyede bir yazıyoruz?
5. Belgedeki bir resim bağlantısını yüklemek neden sorun olurdu?
6. Docling'in daha iyi olduğunu şu an neden iddia edemeyiz?

## Mülakat cümlesi

> "İkinci parser'ı aynı arayüzle ekledim ve isteğe bağlı tuttum. Tablo yapısı daha iyi, ama imaj yedi kat büyüyor. Varsayılanı değiştirmeden önce cevap kalitesine etkisini ölçeceğim."
