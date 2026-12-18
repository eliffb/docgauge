# Gün 27: Multimodal mod

Bugün modelin belge parçalarının metnine ek olarak, bulunan **sayfaların resmini** de görebilmesini sağladık. Karar ve gerekçeler: [ADR 15](../adr/0015-pages-as-images.md).

## 1. Multimodal ve vision model

**Multimodal** bir model birden fazla türde girdi alabilir: metin, resim, bazen ses. Resim okuyabilen modellere **vision model** (görme yeteneği olan model) denir. Claude bir vision model; yerelde Qwen2.5-VL ya da Llama 3.2 Vision gibi modeller var.

Neden gerekli? Metin çıkarma bir sayfanın **düzenini** kaybeder:

- Bir tablodaki hücrenin hangi satıra ve sütuna ait olduğu,
- grafikler, şemalar,
- mühür, imza, kutucuklu formlar.

Belediye Gelirleri Kanunu'ndaki tarife tabloları bunun iyi bir örneği: metinde sayılar art arda dizilir, hangi tutarın hangi kaleme ait olduğu kaybolabilir. Resimde ise model tabloyu bir insan gibi görebilir.

## 2. Resim de token tutar

Modeller resmi küçük karelere (**patch**) bölüp her kareyi token gibi işler. Kabaca:

- Claude: `genişlik × yükseklik / 750` token. 1280 piksellik bir sayfa yaklaşık 1500-1600 token.
- Qwen2.5-VL: her 28×28 piksellik kare bir token. Aynı sayfa yine yaklaşık 1500 token.

Yani **tek bir sayfa resmi, beş metin parçasının toplamı kadar** yer kaplıyor. Bu yüzden:

- En fazla 4 sayfa gönderiyoruz, en alakalılardan başlayarak.
- İki kaynak aynı sayfadaysa sayfa bir kez gidiyor.
- Resmi 1280 piksele küçültüp **JPEG** olarak sıkıştırıyoruz. Claude daha büyüğünü zaten küçültüyor; tablolar bu boyutta okunabiliyor.

Sayfayı resme **PDFium** çiziyor (metin çıkarmada kullandığımız `pypdfium2`, [ADR 3](../adr/0003-pypdfium2.md)). Bu işe **rendering** (çizdirme) denir: PDF'teki çizim komutları piksellere dönüşür.

## 3. Context window ve sessiz kesme

Bir modelin **context window**'u (bağlam penceresi), bir seferde okuyup yazabileceği toplam token sayısıdır. Prompt + cevap bu sınırı aşamaz.

Ollama'da bunun tehlikeli bir yanı var: varsayılan sınır **4096 token** ve daha uzun bir prompt geldiğinde hata vermiyor, **baştan kesiyor**. Başta ne var? Sistem prompt'u, yani kurallar. Model kuralları hiç görmeden cevap veriyor ve biz bunu fark etmiyoruz.

Önlem (`AnswerService.fit`):

1. Model ayarına `context_tokens` yazılır (sunucudaki değerle aynı olmalı).
2. Prompt'un boyutu tahmin edilir: karakter sayısı / 3, artı resim başına 1600 token. 3 temkinli bir sayı: Türkçe, İngilizceden daha çok token tutar.
3. Sığmazsa **en az alakalı** kaynaklar sondan atılır ve bir uyarı loglanır.

Bu önlem metin modunu da koruyor: 8 kaynak, 1024 token cevapla birlikte 4096'ya sığmıyor.

Ollama'da sınırı yükseltmek için iki yol var: sunucuda `OLLAMA_CONTEXT_LENGTH` ortam değişkeni ya da bir **Modelfile** ile türetilmiş model:

```
FROM qwen2.5vl:3b
PARAMETER num_ctx 12288
```

`ollama create docgauge-qwen2.5vl-3b-12k -f Modelfile` aynı ağırlıkları kullanan yeni bir isim oluşturur; tekrar indirme yapmaz.

## 4. Resim kanıt değil, okuma yardımı

Alıntıları metne karşı doğruluyoruz (Gün 23). Resimdeki bir yazıyı ise doğrulayamayız: bunun için yine OCR gerekir ve o zaten metinde var. Bu yüzden kural şu:

- Model hem metni hem resmi alıyor.
- Resmi tabloları ve düzeni **okumak** için kullanıyor.
- Alıntıyı **metinden** kopyalıyor. Prompt `answer-pages-v1` bunu açıkça söylüyor.

Böylece multimodal mod, Gün 23'teki güvenceyi (her alıntı kaynakta gerçekten var) bozmuyor.

## 5. İzlenebilirlik

Her kaynağın kaydında `image_pages` alanı var: o kaynağın hangi sayfaları modele resim olarak gitti. Ekranda cevabın altında "2 pages as images" yazıyor. Bir cevaba sonradan bakan kişi, modelin neyi gördüğünü bilir. Bu, Gün 24'teki **retrieval trace** fikrinin devamı.

## 6. Yetenek kontrolü sunucuda

Hangi modelin resim okuyabildiğini sunucu ayarı söylüyor (`"vision": true`). Ekran "Show the pages" kutusunu yalnızca böyle bir model için gösteriyor, ama asıl kontrol API'de: resim okuyamayan bir modele `mode: "pages"` gelirse `400 model_cannot_see` dönüyor. Ekrandaki kontrol kolaylık; kural sunucuda. İstemciden gelen her istek değiştirilebilir, bu yüzden sunucu istemciye güvenmez.

## 7. Ölçüm

`dataset answer --pages`, aynı vision modeli aynı sorularda resimli ve resimsiz çalıştırıyor. Sonuçlar [experiments/results/answers.md](../../experiments/results/answers.md) tablosunda.

## Kendin dene

```powershell
ollama pull qwen2.5vl:3b
```

`.env` dosyasındaki `DOCGAUGE_LLM_MODELS` listesine bir vision model ekle (`"vision": true`, `"context_tokens"` sunucudaki sınırla aynı). Sonra `docker compose up -d api` ve http://127.0.0.1:3000/chat.

1. Bir tablo sorusu sor, önce kutu kapalı, sonra "Show the pages" açık. Cevap değişti mi? Süre ne kadar uzadı?
2. Cevabın altındaki satırda kaç sayfanın resim olarak gittiği yazıyor mu?
3. Llama 3 gibi resim okuyamayan bir model seçince kutu kayboluyor mu?

## Sorular

1. Bir PDF sayfasının resmi, metninin göremediği hangi bilgileri taşır?
2. Bir sayfa resmi yaklaşık kaç token tutar? Neden en fazla 4 sayfa gönderiyoruz?
3. Ollama uzun bir prompt'u baştan kesince ne kaybolur? Bunu nasıl önlüyoruz?
4. Alıntıyı neden resimden değil metinden istiyoruz?
5. "Show the pages" kutusu ekranda gizli olsa bile, sunucu neden yine de kontrol ediyor?
6. Bir Modelfile ne işe yarar? `ollama create` modeli yeniden indirir mi?
