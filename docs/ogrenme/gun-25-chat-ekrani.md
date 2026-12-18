# Gün 25: Chat ekranı

**Ne kurduk?** Tarayıcıda bir chat ekranı. Soldan sağa üç bölüm var: konuşmalar, sohbet ve kaynağın PDF sayfası. Cevap model yazdıkça görünüyor. Cevaptaki `S1` gibi bir işarete tıklayınca o kaynağın sayfası açılıyor ve alıntı sarıyla işaretleniyor. Başka bir şirkette çalışan (hosted) bir model seçilirse, belge parçaları gönderilmeden önce kullanıcıdan onay isteniyor.

Kod: [chat.tsx](../../frontend/src/app/chat/chat.tsx), [answer.tsx](../../frontend/src/app/chat/answer.tsx), [source-panel.tsx](../../frontend/src/app/chat/source-panel.tsx), [pdf-page.tsx](../../frontend/src/components/pdf-page.tsx), [sse.ts](../../frontend/src/lib/sse.ts), [quote.ts](../../frontend/src/lib/quote.ts), [proxy](../../frontend/src/app/api/v1/[...path]/route.ts). Testler: [sse.test.ts](../../frontend/src/lib/sse.test.ts), [quote.test.ts](../../frontend/src/lib/quote.test.ts).

## 1. Akışı tarayıcıda okumak

Gün 24'te tarayıcının hazır `EventSource` sınıfının yalnızca GET yaptığını söylemiştik. Biz soruyu POST ile gönderiyoruz, bu yüzden akışı `fetch` ile alıp kendimiz okuyoruz:

```ts
const { response } = await api.POST("/api/v1/workspaces/{workspace_id}/chat", {
  body: { question, model_id }, parseAs: "stream", signal,
});
for await (const event of readEvents<ChatEvent>(response.body!)) { ... }
```

`response.body` bir **ReadableStream**: veri geldikçe parça parça okunabilen bir akış. `readEvents` bu parçaları birleştiriyor, boş satır gördükçe bir olay çıkarıyor ve `data:` satırındaki JSON'u ayrıştırıyor. Parçalar olayların ortasında, hatta bir harfin ortasında bitebilir:

- **Olayın ortasında:** bitmemiş kısım bir tamponda (buffer) bekliyor, sonraki parçayla birleşiyor.
- **Harfin ortasında:** UTF-8'de `ü` iki bayttır. İlk bayt bir parçada, ikincisi diğerinde gelebilir. `TextDecoder`'a `{ stream: true }` verilince yarım harfi saklayıp sonraki parçayla tamamlıyor. Bu seçenek olmasa ekranda `�` görünürdü.

Testler akışı her olası noktadan ikiye bölüp aynı olayların çıktığını ve harfin ortasından bölünen `ü`'nün bozulmadığını kontrol ediyor.

## 2. Durdurma: AbortController

"Stop" düğmesi bir **AbortController**'ı tetikliyor. `fetch` iptal ediliyor, bağlantı kapanıyor. Sonra zincir şöyle ilerliyor:

```
tarayıcı (abort) → Next proxy (request.signal) → API bağlantısı kapanır
→ FastAPI görevi iptal eder → yazılan kısım "stopped" olarak kaydedilir (Gün 24, shield)
```

Proxy, tarayıcının sinyalini API isteğine geçiriyor (`signal: request.signal`); geçirmeseydi model kimse okumadığı halde yazmaya devam ederdi. Ekran 1 saniye sonra konuşmayı sunucudan yeniden okuyor, çünkü kayıt bağlantı kapandıktan hemen sonra yapılıyor.

## 3. Sıkıştırma ve tamponlama

Sunucular cevabı gzip ile sıkıştırabilir. Sıkıştırıcı verimli çalışmak için bir blok dolana kadar bekler, bu da akışta olayların toplu ve geç gelmesi demek. Proxy, SSE cevaplarına iki başlık ekliyor:

- `Cache-Control: no-cache, no-transform`: aradaki hiçbir katman cevabı değiştirmesin, sıkıştırmasın.
- `X-Accel-Buffering: no`: nginx gibi bir ters proxy cevabı biriktirmesin.

Bunu geliştirme sunucusunda değil, **üretim derlemesinde** (`next build` + `next start`) denedik, çünkü sıkıştırma yalnızca orada var. Metin 5. saniyeden itibaren saniyede yaklaşık 60 karakter büyüdü, yani olaylar biriktirilmeden geldi.

## 4. Önbelleği akışla doldurmak

Konuşma TanStack Query önbelleğinde tutuluyor (`["conversation", id]`). Cevap yazılırken sunucuya tekrar sormak yerine önbellek olaylardan güncelleniyor:

- `retrieval` geldi: soru kaydedildi, önbelleğe ekleniyor.
- `token` geldi: ilerleme kartı "Writing the answer…" adımına geçiyor. Metin ekranda gösterilmiyor (bkz. bölüm 10).
- `done` geldi: kaydedilen cevap, kaynaklarıyla birlikte önbelleğe ekleniyor ve ilerleme kartı kalkıyor.

Yeni bir konuşmanın kimliği ilk olayda geliyor. Adres `?c=<id>` olarak güncelleniyor (`history.replaceState`), böylece sayfa yenilenince ya da bağlantı paylaşılınca aynı konuşma açılıyor.

## 5. Alıntıyı PDF'te işaretlemek

pdf.js bir sayfayı iki katman olarak çiziyor: görüntü (canvas) ve üstünde görünmez bir **metin katmanı**. Metin seçebilmen bu katman sayesinde. Katman sayfayı **parçalar** halinde veriyor; bir parça bazen bir satır, bazen bir kelimenin yarısı.

Alıntı birkaç parçaya yayılabildiği için `findQuote` şöyle çalışıyor:

1. Parçaların her harfini karşılaştırma biçimine çeviriyor (küçük harf, Türkçe I/ı, tırnaklar tek tip) ve her harfin hangi parçadan geldiğini not ediyor.
2. Boşlukları ve tireleri tamamen atıyor: parçalar arasında boşluk olup olmadığı bilinmiyor.
3. Alıntıyı bu birleşik metinde arıyor; bulduğu harflerin parçalarını işaretliyor.

react-pdf'in `customTextRenderer` özelliği her parçanın HTML'ini değiştirmemize izin veriyor; işaretli parçalar `<mark>` içine giriyor. CSS, işaretin yalnızca rengini gösteriyor; metin katmanı şeffaf kalıyor.

**Güvenlik:** parça metni PDF'ten geliyor ve HTML olarak ekleniyor. Bir PDF'in içinde `<img onerror=...>` gibi bir metin olabilir. Metni eklemeden önce `&`, `<`, `>` gibi karakterleri kaçırıyoruz (escape). react-pdf de ayrıca temizliyor, ama iki savunma bir savunmadan iyidir (**defense in depth**).

**Taranmış sayfalar:** taranmış bir PDF'te metin katmanı yok, metni biz OCR ile çıkardık (Gün 8). Böyle bir sayfada alıntı resmin üzerinde işaretlenemez. Panel bunu söylüyor ve belge görünümüne bağlantı veriyor.

## 6. Hosted model: gizlilik varsayılan olsun

Hosted bir model (Claude gibi) cevap vermek için sorunun ve bulunan belge parçalarının başka bir şirkete gönderilmesini gerektirir. Bu bir **veri paylaşımı** ve kullanıcının bilerek karar vermesi gerekiyor:

- **Varsayılan yerel model:** liste yerel bir modelle açılıyor; belgeler makineden çıkmıyor. Buna **privacy by default** denir.
- **Açık onay:** hosted model seçilince bir uyarı çıkıyor ve "Send them to Claude" kutusu işaretlenmeden "Ask" düğmesi kapalı kalıyor. Onay sayfa açık kaldığı sürece ve yalnızca o model için geçerli.
- **Bilgi sunucudan geliyor:** bir modelin hosted olup olmadığını API söylüyor (`GET /models`, `hosted` alanı, Gün 22). Ekran bunu tahmin etmiyor.

## 7. Bir React hatası: aynı öğe, iki düğme

Model yazarken "Stop", bitince "Ask" düğmesi görünüyor. İlk sürümde "Stop"a basınca "Please fill out this field" uyarısı çıktı. Neden?

React, aynı yerde aynı türden bir öğe görünce onu **yeniden kullanır**; yalnızca özelliklerini değiştirir. "Stop"a basıldığında React, tıklama olayı bitmeden ekranı güncelledi ve aynı `<button>` öğesi `type="button"`'dan `type="submit"`'e döndü. Tarayıcı tıklamanın varsayılan işini yaparken düğmeyi artık form gönderen bir düğme olarak gördü ve boş formu göndermeye çalıştı.

Çözüm: iki düğmeye ayrı `key` vermek (`key="stop"`, `key="ask"`). Farklı key, React için "bu başka bir öğe" demek; eskisini atıp yenisini oluşturuyor. Hatayı tarayıcıda gerçek bir tıklamayla bulduk; tip kontrolü ve lint bunu yakalayamazdı.

## 8. Test araçları

- **`node:test`:** Node'un kendi test aracı. Node 24, TypeScript dosyalarını doğrudan çalıştırabiliyor (tipleri atarak, **type stripping**). Bu yüzden `sse.ts` ve `quote.ts` için ek bir paket kurmadık: `npm test`. CI da artık bunu çalıştırıyor.
- **Playwright ile elle deneme:** ekranı başsız (headless) bir tarayıcıda açıp soru sorduk, kaynağa tıkladık, "Stop"a bastık ve ekran görüntüsü aldık. Kalıcı tarayıcı testleri Gün 28'de, sahte modelle yazılacak.
- **Ölçerken dikkat:** ilk ölçümde cevap 44 saniyede bitmiş gibi göründü. Kaydedilen mesaj ise 13,8 saniye diyordu. Fark test betiğindendi: betik, ekrandan kalkmış bir öğeyi 30 saniye boyunca beklemişti. Ölçümü okumadan önce, ölçen aracın kendisinden şüphe et.

## 9. Erişilebilirlik

- `role="status"`: "Searching…", "Writing…" gibi durum yazıları ekran okuyucuya sessizce okunuyor. Her kelimeyi okutmuyoruz, bu çok gürültülü olurdu.
- `aria-busy`: cevap yazılırken o bölümün hâlâ değiştiğini söylüyor.
- `role="alert"`: hatalar hemen okunuyor.
- `aria-current`: listede açık olan konuşmayı belirtiyor.
- Enter soruyu gönderiyor, Shift+Enter yeni satır açıyor. `isComposing` kontrolü, harfleri birleştirerek yazılan dillerde yarım kelimeyle gönderimi engelliyor.

## 10. Tasarım kararı: cevap ve kaynaklar birlikte

İlk sürümde cevap kelime kelime yazılıyordu ve kaynaklar, alıntılar kontrol edildikten sonra en sonda geliyordu. Ekranda önce `S1` gibi tıklanamayan işaretler, birkaç saniye sonra kaynak kartları belirdi. Bu dağınık görünüyordu: kullanıcı bir cevabı okumaya başlıyor, sonra altına yeni şeyler ekleniyordu. Ayrıca kaynağı henüz kontrol edilmemiş bir cümle "doğru" gibi okunuyordu.

Şimdiki düzen:

- Sunucu yine akış (SSE) gönderiyor. Akış artık metni göstermek için değil, **ilerlemeyi** göstermek ve "Stop"u mümkün kılmak için kullanılıyor.
- Ekranda üç adımlı bir kart var: "Searching the documents", "Reading 5 parts", "Writing the answer and checking its quotes". Yanında geçen saniye yazıyor.
- Cevap, kaynak kartları ve tıklanabilir `S1` işaretleri, sunucu cevabı kaydettiği anda **tek seferde** geliyor.

Bedeli: ilk kelime artık 5 saniyede değil, cevabın tamamı bittiğinde (yaklaşık 10-15 saniye) görünüyor. Bunu bilerek seçtik. Bu projede amaç **kanıta dayalı** cevap; kontrol edilmemiş metni göstermemek, hızlı görünmekten önemli. Bu tür bir seçime **trade-off** (ödünleşim) denir: bir şeyi kazanırken başka bir şeyden vazgeçersin.

Ayrıca yeni görünüm:

- Ekran pencereyi dolduruyor: mesajlar kayıyor, soru kutusu altta sabit kalıyor.
- Kaynaklar kart olarak görünüyor: dosya adı, sayfa, alıntı ve "Quote found" ya da "Not verified" durumu. Modelin okuduğu ama kullanmadığı parçalar altta küçük etiketler.
- Modeller biraz Markdown yazıyor (`* madde`, `**kalın**`). `tidy` bunları sade metne çeviriyor (`frontend/src/lib/tidy.ts`, testleriyle).
- Küçük ekranda konuşma listesi bir seçim kutusuna dönüşüyor, kaynak sayfası tam ekran açılıyor.

## Kendin dene

```powershell
docker compose up --build -d
```

Sonra http://127.0.0.1:3000/chat adresini aç.

1. Bir soru sor. İlerleme kartı adım adım ilerliyor mu? Cevap ve kaynaklar aynı anda mı geliyor, kaç saniye sürüyor?
2. `S1`'e tıkla. Sağda doğru sayfa açıldı mı, alıntı işaretlendi mi? İşaretlenen yer cevabı gerçekten destekliyor mu?
3. "Also given to the model" etiketlerine bak. Cevabı içeren parça orada mı, yani model onu okuyup kullanmamış mı?
4. Uzun bir cevap yazılırken "Stop"a bas. Sayfayı yenile: cevap "Stopped" olarak duruyor mu?
5. Sayfayı yenile ve adres çubuğuna bak: `?c=...` aynı konuşmayı açıyor mu?

## Sorular

1. `EventSource` yerine neden `fetch` ve `ReadableStream` kullandık?
2. `TextDecoder`'daki `{ stream: true }` hangi sorunu çözüyor?
3. "Stop"a basınca sunucuda neler oluyor? Proxy `request.signal`'ı geçirmeseydi ne olurdu?
4. Sıkıştırma akışı nasıl bozar? Bunu neden üretim derlemesinde denedik?
5. Alıntı neden doğrudan aranmıyor da harf harf parçalara bağlanıyor? Boşlukları neden atıyoruz?
6. PDF metnini HTML'e eklerken neden kaçırıyoruz (escape)? "Defense in depth" ne demek?
7. Taranmış bir sayfada alıntı neden resmin üzerinde işaretlenemiyor?
8. Hosted model için hangi önlemleri aldık? "Privacy by default" ne demek?
9. "Stop" düğmesi neden formu gönderdi? `key` bunu nasıl düzeltti?
10. Metni kelime kelime göstermeyi neden bıraktık? Bunun bedeli ne, akış neden hâlâ kullanılıyor?
