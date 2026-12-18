# Gün 35: Deneyler ekranı

Gün 31'de deneyler API'ye taşındı, Gün 29'da iki ayarı karşılaştıran paired bootstrap yazıldı.
Bugün ikisini bir ekranda birleştiriyoruz. Ekran şu soruya cevap veriyor: "Yeni ayar
eskisinden iyi mi, bu fark şanstan büyük mü ve hangi sorularda ayrılıyorlar?"

![Deney sayfası](../images/experiments.png)

## 1. Üç ekran, iki yeni uç nokta

| Ekran | Uç nokta | Ne gösterir |
|---|---|---|
| Deney listesi | `GET /workspaces/{id}/experiments` | Ad, veri seti, durum, koşu sayısı, harcama |
| Deney sayfası | `GET /experiments/{id}` (Gün 31) | Her koşunun metrikleri, %95 aralığıyla |
| Karşılaştırma | `GET /experiments/{id}/compare?first=&second=` | Metrik farkları ve soru bazında sonuçlar |

Karşılaştırmayı tarayıcıda değil sunucuda hesaplıyoruz, çünkü puanlama kodu (`score_report`,
`compare`) Python'da zaten var ve testli. Aynı hesabı TypeScript'te ikinci kez yazmak, iki
uygulamanın bir gün farklı sonuç vermesi demek. **Kuralın tek bir yerde olması** (single source
of truth) burada da geçerli.

Kod: [benchmark.py (API)](../../backend/app/api/v1/benchmark.py),
[experiment-view.tsx](../../frontend/src/app/experiments/[id]/experiment-view.tsx)

## 2. Sayıyı aralığıyla göstermek

Tabloda her pay (örneğin Correct %78) bir çubukla gösteriliyor. Nokta tahmini, çizgi %95
bootstrap aralığı. Neden?

- 40 soruda %78 ile %66 arasındaki fark büyük görünüyor. Aralıklar üst üste biniyorsa
  bu fark tek başına bir şey kanıtlamaz.
- Sadece sayı gösteren bir ekran, okuyanı küçük farklara anlam yüklemeye iter. Aralık bu
  yanılgıyı görünür kılıyor.

Erişilebilirlik: çubuk yalnızca görsel. Aynı bilgi ekran okuyucu için gizli bir metinde
(`sr-only`) ve fare ile üzerine gelince (`title`) yazıyla da var. Bilgi asla yalnızca renkle
veya şekille verilmiyor.

## 3. İki aralık örtüşüyor, yine de fark var: paired karşılaştırma

İki koşunun ayrı ayrı aralıklarına bakmak yanıltıcı olabilir. İki ayar **aynı sorulara**
cevap verdi. Bir soru zorsa ikisi için de zordur. Paired bootstrap, soru bazında farkı
(`b - a`) yeniden örnekliyor. Böylece sorudan gelen ortak oynaklık düşüyor ve aralık daralıyor.

Ekrandaki örnek: Correct %78 → %66, fark −12 puan (−25 ile −3 arası). Aralık sıfırı
içermiyor, ekran "the baseline is better" diyor. Grounded için fark +13 puan, ama aralık
(−6, +31) sıfırı içeriyor. Ekran "not decided" diyor, daha fazla soru gerek.

"4 of 32" gibi sayılar da gösteriliyor. **Ayrışan soru sayısı** (discordant pairs) küçükse,
farkın birkaç soruya dayandığını gösterir: o soruları okumak gerekir.

## 4. Soru bazında fark: sayıdan örneğe

Bir metrik seçilince liste yalnızca iki koşunun ayrıldığı soruları gösteriyor ("Only where the
runs differ"). Satır açılınca beklenen cevap ve iki model cevabı yan yana. Bu ekran bir
**hata analizi** (error analysis) aracı. Ortalama "ne kadar" sorusunu cevaplar, örnekler ise
"neden" sorusunu.

Örnek: `kvkk-01` sorusunda answer-v2 doğru sayıyı (otuz gün) atlamış, başvurunun nasıl
cevaplanacağını anlatmış. Doğru alıntı, yanlış cevap. Prompt'u değiştirmeden önce bu tür
örneklere bakmak gerekir.

## 5. Çalışan deneyi izlemek: polling

Deney worker'da çalışırken liste ve deney sayfası 5 saniyede bir yenileniyor (react-query
`refetchInterval`). Deney bitince yenileme kendiliğinden duruyor: aralık, verideki durum
"çalışıyor" olduğu sürece veriliyor. WebSocket veya SSE daha anlık olurdu, ama dakikalar
süren bir iş için 5 saniyelik gecikme önemsiz ve polling çok daha basit.

## 6. Yalıtım testi yeni uç noktaları kendiliğinden buldu

Gün 6'daki yalıtım testi uç nokta listesini uygulamanın OpenAPI şemasından okuyor. Yeni
`compare` uç noktası eklenince test kendiliğinden onu da denedi ve kırıldı. Sebep yalıtım
hatası değildi: `first` ve `second` parametreleri olmadan istek 422 dönüyordu ve sahiplik
kontrolüne hiç ulaşamıyordu. Teste koşu anahtarı eklendi. Artık başka bir kullanıcının
deneyi de, var olmayan bir deney gibi 404 dönüyor.

Bu, testin listesini elle tutmamanın faydası: **yeni bir uç nokta test edilmeden eklenemez.**

Kod: [test_isolation.py](../../backend/tests/integration/test_isolation.py)

## Sorular

1. Karşılaştırma neden tarayıcıda değil sunucuda hesaplanıyor?
2. İki koşunun ayrı %95 aralıkları örtüşüyor. Paired karşılaştırma yine de "fark var"
   diyebilir mi? Neden?
3. "better on 0 and worse on 4 of 32" ne anlatıyor? Bu sayılar küçükken neye dikkat etmek gerekir?
4. Aralık çubuğu ekran okuyucuya nasıl aktarılıyor?
5. Polling ne zaman duruyor? WebSocket neden seçilmedi?
6. Yalıtım testi yeni uç noktada neden 422 aldı ve bu neden bir yalıtım hatası değildi?
