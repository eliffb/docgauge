# Gün 11: Belge listesi ve yükleme

**Ne kurduk?** Sürükle bırak ile yükleme, ilerleme çubuğu, kendini yenileyen belge listesi ve silme.

## 1. Sunucudaki veri, arayüzdeki veri

Arayüzde iki tür durum (**state**) var:
- **Client state:** "Dosya şu an alanın üzerinde mi?" Yalnızca tarayıcıyı ilgilendirir, `useState` yeter.
- **Server state:** Belge listesi. Asıl kopyası sunucudadır, bizdeki eskiyebilir.

İkincisi için **TanStack Query** kullanıyoruz: önbellek, yeniden deneme, yenileme ve "yükleniyor / hata" durumlarını yönetir.

- `queryKey`: verinin önbellekteki adı. `["documents", workspaceId]`
- `invalidateQueries`: "bu veri eskidi, yeniden al". Yükleme ve silmeden sonra çağrılır.

Kod: [documents.tsx](../../frontend/src/app/documents/documents.tsx)

## 2. Polling

Belge arka planda işleniyor, arayüz bunu nereden bilecek?

| Yöntem | Anlamı |
|---|---|
| **Polling** | Belirli aralıkla sormak |
| **SSE** | Sunucu tek yönlü haber gönderir |
| **WebSocket** | İki yönlü açık bağlantı |

Biz 2 saniyede bir soruyoruz ama **yalnızca işlenen belge varken**. Hepsi bitince durur. En basit yeterli çözüm bu. M3'te cevapları kelime kelime göstermek için SSE gerekecek.

## 3. Cursor ve "Show more"

Gün 3'te yaptığımız cursor burada işe yarıyor: `next_cursor` doluysa düğme görünür. `useInfiniteQuery` sayfaları birleştirir.

## 4. İlerleme çubuğu ve XMLHttpRequest

Modern `fetch` yükleme ilerlemesini bildiremez. Eski `XMLHttpRequest` bildirir, bu yüzden yalnızca orada onu kullandık. Yeni araç her zaman her işi yapmaz.

Kod: `uploadDocument`, [api.ts](../../frontend/src/lib/api.ts)

## 5. Testin bulduğu hata

51 MB'lık dosya testinde arayüz sonsuza dek "yükleniyor" durumunda kaldı. Sebep:

1. API `Content-Length` başlığına bakıp hemen `413` dedi. Doğru davranış.
2. Tarayıcı hâlâ dosyayı gönderiyordu ve bitirmeden yanıta bakmadı.
3. Karşıda okuyan kimse kalmadığı için gönderim bitmedi.

Çözüm: API sınırı `/me` yanıtında bildiriyor, arayüz büyük dosyayı **hiç göndermiyor**.

Sunucudaki kontrol yine duruyor. **İstemci kontrolü kullanıcı deneyimi, sunucu kontrolü güvenlik içindir**; biri diğerinin yerine geçmez.

## 6. Erişilebilirlik (accessibility)

- Sürükle bırak alanı aslında bir dosya girişidir, klavyeyle de kullanılır.
- Her silme düğmesinin adı farklıdır: "Delete rapor.pdf". Ekran okuyucu kullanan kişi hangisi olduğunu duyar.
- Hatalar `role="alert"` ile duyurulur.

Yan faydası: Playwright testleri öğeleri bu adlarla bulur. Erişilebilir arayüz, test edilebilir arayüzdür.

## Kendini sına

1. Server state ile client state farkı nedir?
2. Polling ne zaman durur, neden önemli?
3. Arayüz boyutu kontrol ediyorsa API neden hâlâ kontrol ediyor?
4. Yüklemede neden `fetch` kullanmadık?
