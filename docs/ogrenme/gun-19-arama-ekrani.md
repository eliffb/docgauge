# Gün 19: Arama ekranı

**Ne kurduk?** Tarayıcıda soru yazılan bir arama sayfası. Her sonuç hangi belgenin hangi sayfasından geldiğini ve aramanın her adımında kaçıncı sırada, hangi puanla bulunduğunu gösteriyor. Sonuca tıklayınca o sayfa açılıyor.

## 1. Neden her adımın sırası görünüyor?

Bir arama sonucu "neden burada?" sorusuna cevap vermiyorsa ayarlarını düzeltemezsin. Her sonucun altında şu satır var:

```
By meaning: #1 (0.775)   By words: #1 (0.300)   Reranker: #1 (1.00)   Combined: 0.0328
```

Buna **açıklanabilirlik** (explainability) denir. Örneğin doğru sayfa 4. sıradaysa ve "By words: not found" yazıyorsa sorunun kelime aramasında olduğunu hemen görürsün: soruda belgedekinden farklı bir kelime kullanılmıştır. Gün 21'deki ölçümde de aynı bilgiye bakacağız.

## 2. Puanlar birbiriyle karşılaştırılamaz

| Adım | Puan nedir? | Aralık |
|---|---|---|
| By meaning | Cosine benzerliği | -1 ile 1 |
| By words | `ts_rank_cd` | 0'dan yukarı, üst sınırı yok |
| Combined | RRF: her listedeki sıra için 1/(60 + sıra) toplamı | En fazla 2/61 ≈ 0,033 |
| Reranker | Cross-encoder'ın kararı | 0 ile 1 |

0,3'lük kelime puanı 0,775'lik anlam puanından "kötü" değildir, farklı cetvellerle ölçülmüşlerdir. Bu yüzden ekranda puanın yanında **sıra** da var ve RRF puanları değil sıraları birleştiriyor (Gün 17).

Fareyi bir adımın üstüne getirince puanın ne olduğunu anlatan kısa bir açıklama çıkıyor (`title` özelliği).

## 3. Anlam araması her zaman bir şey bulur

Ekran görüntüsünde ilginç bir şey var: soruyla hiç ilgisi olmayan parçalar da "By meaning: #3 (0.00)" ile listede. Anlam araması "en yakın" vektörleri getirir. En yakın olan çok uzak olsa bile yine en yakındır.

Kelime araması ise eşleşen kelime yoksa boş döner. Bu yüzden "Words only" ile ilgisiz bir soru "Nothing found." gösteriyor, "Meaning and words" ise yine de bir şeyler gösteriyor.

Bu, M3 için önemli bir ders: **cevabı belgede olmayan sorular**. Model, ilgisiz parçalara dayanarak cevap uydurmamalı. O zaman eşik değeri ya da "bilmiyorum" deme yeteneği konuşacağız.

## 4. Sunucu ne yapabildiğini söylüyor

Reranker yalnızca GPU ayarıyla açık. Kapalıyken `"rerank": true` gönderen istek 400 hatası alıyor (Gün 18). Arayüz kullanıcıyı bu hataya düşürmemeli, bu yüzden `/me` cevabına bir alan ekledik:

```json
{ "email": "...", "workspaces": [...], "reranking_available": false }
```

Kapalıysa kutucuk soluk ve tıklanamaz, yanında "Reranking is not set up on this server." yazıyor. Buna **capability discovery** (yetenek keşfi) denir: istemci, sunucunun hangi özellikleri desteklediğini sorup ona göre davranır. Önce deneyip hata almaktan iyidir.

Kod: [me.py](../../backend/app/api/v1/me.py), [page.tsx](../../frontend/src/app/search/page.tsx)

## 5. Soru neden adreste değil?

Gün 12'de sayfa numarasını adrese koymuştuk (`?page=2`), böylece bağlantı paylaşılabiliyordu. Soru için bunu bilerek yapmadık:

- Sorular özel olabilir ("X firmasıyla sözleşmemiz feshedilirse ne öderiz?").
- Adresler tarayıcı geçmişinde, sunucu loglarında ve proxy kayıtlarında kalır.

Aynı sebeple arama API'si `GET` değil `POST` kullanıyor; soru isteğin gövdesinde gidiyor (Gün 17).

**Peki geri tuşu?** Sonuçtan bir belgeye gidip geri dönünce aynı sonuçları görmek istersin. Bunu iki şey sağlıyor:

1. Son arama, dosyadaki bir değişkende (`lastRequest`) duruyor. Sayfalar arası geçişte JavaScript dosyası yeniden yüklenmediği için değer korunuyor. Sekme kapanınca ya da sayfa yenilenince kaybolur; bilerek böyle.
2. TanStack Query sonuçları önbellekte tutuyor, aynı soru için API'ye tekrar gitmiyor.

**Tuzak:** Bu değişken yalnızca tarayıcıda, kullanıcı "Search" tuşuna basınca değişiyor. Sunucuda değiştirseydik, aynı sunucu süreci bütün kullanıcılara hizmet verdiği için bir kullanıcının sorusu başka birinin ekranında görünebilirdi. Sunucudaki modül değişkenleri **bütün isteklerin ortak** değişkenleridir.

Kod: [search.tsx](../../frontend/src/app/search/search.tsx)

## 6. Önbellek ayarları

```ts
useQuery({
  queryKey: ["search", request],   // soru, mod ve reranker seçimi
  enabled: request !== null,       // henüz soru yoksa hiç istek atma
  staleTime: 5 * 60_000,           // 5 dakika boyunca sonuç "taze"
  refetchOnWindowFocus: false,     // sekmeye dönünce tekrar arama
});
```

- **queryKey:** Önbelleğin anahtarı. Mod ya da kutucuk değişince anahtar değişir, yeni arama yapılır.
- **staleTime:** Gün 11'deki belge listesinde sonuçlar hep "bayat" sayılıyordu, çünkü durum değişiyordu. Burada reranker pahalı olabilir, bu yüzden 5 dakika boyunca aynı soru tekrar sorulmuyor.
- **Aynı soruyu tekrar göndermek:** Anahtar değişmediği için normalde hiçbir şey olmazdı. Kullanıcı bilerek tekrar bastıysa belki yeni belge yüklemiştir, bu yüzden `refetch()` ile yeniden arıyoruz.

## 7. Küçük arayüz ayrıntıları

| Ayrıntı | Neden? |
|---|---|
| `<input type="search">` | Ekran okuyucu bunu "arama kutusu" (`searchbox`) olarak tanır, mobilde klavye "Ara" tuşu gösterir |
| Sonuçlar `<ol>` | Sıra anlamlı, ekran okuyucu "liste, 10 öğe" der |
| `<dl>`, `<dt>`, `<dd>` | Ad ve değer çiftleri için HTML'in kendi yapısı (description list) |
| `aria-current="page"` | Üst menüde hangi sayfada olduğunu ekran okuyucuya da söyler |
| `role="status"` / `role="alert"` | "Searching…" sessizce, hata mesajı hemen okunur |
| `line-clamp-5` | Uzun parçanın yalnızca ilk 5 satırı, "Show all" ile tamamı |
| Kontrolsüz form (`FormData`) | Her tuş vuruşunda yeniden çizim yok, değerler gönderilince okunuyor |

## 8. Test

Tarayıcı testi ([app.spec.ts](../../frontend/e2e/app.spec.ts)) şunları yapıyor:

1. Rastgele bir kelime içeren PDF yükler, hazır olmasını bekler.
2. Üst menüden arama sayfasına gider, o kelimeyle arar.
3. İlk sonucun bu dosyanın 1. sayfası olduğunu, iki aramada da 1. sırada olduğunu kontrol eder.
4. Reranker kutucuğunu işaretler. Test ortamındaki sahte reranker "sorudaki kelimelerin yüzde kaçı metinde var?" diye puanlar, bu yüzden sonuç tam olarak 1.00 olmalı.
5. Sonuca tıklar, adresin `?page=1` olduğunu görür, geri döner ve sonuçların hâlâ orada olduğunu kontrol eder.
6. Aranmayan belge uyarısı için API cevabını değiştirir (`page.route`), "2 documents were not searched" yazısını arar.

Son adımda neden cevabı değiştirdik? Aranmayan belge sayısı, önceki testlerin bıraktığı bozuk dosyalara bağlı. Testin başka testlere bağlı olmasını istemiyoruz; sayıyı kendimiz verince sonuç her seferinde aynı.

## Kendin dene

Uygulamanı güncelle:

```powershell
docker compose -f docker-compose.yml -f docker-compose.docling.yml up -d --build
```

http://127.0.0.1:3000/search adresinde:

1. Belgendeki bir tabloyla ilgili soru sor. Sonuç tablonun sayfasına mı götürüyor?
2. Aynı soruyu "Meaning only" ve "Words only" ile sor. Hangi sonuçlar değişti?
3. Belgede hiç geçmeyen bir konu sor. Hangi modda "Nothing found." görüyorsun, neden?

## Sorular

1. Puanların yanında neden sıra da gösteriyoruz?
2. Anlam araması neden ilgisiz bir soruya da sonuç döndürür? Bu M3'te neden sorun olur?
3. Capability discovery nedir? Burada hangi hatayı önlüyor?
4. Soruyu neden adrese koymadık? Geri tuşu yine nasıl çalışıyor?
5. Sunucuda bir modül değişkenine kullanıcı verisi yazmak neden tehlikeli?
6. `staleTime` ne işe yarar? Belge listesinde neden kullanmadık?
