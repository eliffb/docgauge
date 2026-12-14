# Gün 3: Dosya yükleme

**Ne kurduk?** Kullanıcının PDF gönderebildiği, sahte ve çok büyük dosyaları reddeden, aynı dosyayı iki kez saklamayan bir yükleme akışı.

```
PDF gelir
  → boyut sınırı aşıldı mı?          evet: 413
  → içinde %PDF- imzası var mı?      hayır: 415
  → checksum hesapla
  → bu workspace'te var mı?          evet: 200, mevcut belge
  → dosyayı storage'a yaz
  → belge + iş kaydını tek transaction'da ekle
  → kuyruğa haber ver                202
```

## 1. Streaming: dosyayı parça parça okumak

50 MB'lık dosyayı tek seferde belleğe almak, 20 kullanıcıda 1 GB RAM demektir. Bunun yerine dosyayı 1 MB'lık parçalarla okuruz. Bellek kullanımı dosya büyüklüğünden bağımsız kalır. SHA-256 da parça parça hesaplanabilir.

Kod: `_inspect`, [service.py](../../backend/app/modules/documents/service.py)

## 2. Middleware ve boyut sınırı

**Middleware**, her isteğin endpoint'ten önce geçtiği katmandır.

Sınırı neden endpoint'te değil burada koyduk? FastAPI, endpoint çalışmadan **önce** dosyanın tamamını geçici dosyaya yazar. Endpoint'teki kontrol, disk dolduktan sonra çalışırdı.

İki kontrol var:
1. `Content-Length` başlığı sınırı aşıyorsa hiç okumadan reddet.
2. Bu başlık olmayabilir veya yalan olabilir, o yüzden gelen gerçek baytları da say.

Kod: [middleware.py](../../backend/app/api/middleware.py)

## 3. İstemciye güvenme

- **MIME tipi** (`application/pdf`) istemcinin beyanıdır, herkes istediğini yazabilir. Biz dosyanın içindeki **imzaya** (magic bytes, `%PDF-`) bakarız.
- **Dosya adı** `../../etc/passwd` olabilir. Adı dosya yolunda kullansaydık saldırgan başka klasörlere yazabilirdi. Buna **path traversal** denir. Bizde yol yalnızca UUID'lerden oluşur, ad sadece ekranda gösterilir.

İmza kontrolü dosyanın sağlam bir PDF olduğunu kanıtlamaz, yalnızca bariz yanlışları eler. Asıl kontrol Gün 4'teki parser'dadır.

## 4. Interface ve adapter

`Storage`, "bir depo şunları yapabilmeli" diyen bir sözleşmedir: `put`, `delete`, `local_path`. `FilesystemStorage` bu sözleşmenin diske yazan uygulamasıdır. İleride S3 için ikinci bir uygulama yazarız ve yükleme kodu hiç değişmez.

Python'da bu sözleşmeyi `Protocol` ile yazarız: sınıfın miras alması gerekmez, aynı metotlara sahip olması yeter.

Kod: [storage/](../../backend/app/storage/)

## 5. Atomik yazma

Dosya yazılırken elektrik kesilirse yarım dosya kalır. Çözüm: önce geçici bir ada yaz, bitince asıl ada **taşı**. Aynı diskte ad değiştirme tek adımda olur. Asıl adı gören kişi ya tam dosyayı görür ya hiçbir şey görmez.

## 6. İki sistem arasında tutarlılık

Dosya diskte, kayıt veritabanında. İkisini tek transaction'a alamayız. Öyleyse **hangi hata daha az zararlı?**

| Sıra | Arada çökerse | Sonuç |
|---|---|---|
| Önce kayıt, sonra dosya | Kayıt var, dosya yok | Kullanıcı bozuk belge görür |
| **Önce dosya, sonra kayıt** | Dosya var, kayıt yok | Kimse görmez, biraz disk boşa gider |

İkincisini seçtik. Silerken sıra tersine döner: önce kayıt, sonra dosya.

## 7. Aynı dosyanın aynı anda yüklenmesi

Gün 2'deki race condition burada gerçek oldu. Çözüm tek SQL cümlesi:

```sql
INSERT ... ON CONFLICT (workspace_id, checksum) DO NOTHING RETURNING ...
```

Satır dönmezse yarışı başkası kazanmıştır: kendi dosyamızı sileriz ve mevcut belgeyi döndürürüz. Testimiz aynı dosyayı 10 iş parçacığıyla aynı anda yüklüyor, sonuç tek kayıt ve tek dosya.

## 8. 202 Accepted

200 "işin bitti", 202 "işini aldım, arkada yapacağım" demektir. PDF işlemek uzun sürebileceği için kullanıcıyı bekletmeyiz.

## 9. Tek tip hata formatı

Her hata aynı biçimde döner (RFC 9457, `application/problem+json`):

```json
{"title": "Unsupported Media Type", "status": 415, "code": "not_a_pdf", "detail": "The file is not a PDF."}
```

`detail` insan içindir ve değişebilir. `code` program içindir ve sabit kalır, frontend buna göre davranır.

İş kodu HTTP bilmez: yalnızca `NotAPdfError` fırlatır. Bunun 415 olduğuna API katmanı karar verir.

Kod: [errors.py](../../backend/app/api/errors.py)

## 10. Cursor ile sayfalama

`OFFSET 10000`, veritabanına 10.000 satırı okutup attırır. Ayrıca araya yeni kayıt girerse bir belge iki kez görünebilir. **Cursor** ise "son gördüğüm kayıt buydu, sonrasını ver" der. İndeks sayesinde doğrudan oraya gider.

Kod: [pagination.py](../../backend/app/api/pagination.py)

## Kendini sına

1. Boyut kontrolünü neden yalnızca endpoint'in içinde yapmadık?
2. Dosya adını storage yolunda kullansaydık ne olabilirdi?
3. Yüklerken önce dosyayı, silerken önce kaydı işlememizin ortak mantığı nedir?
4. `ON CONFLICT DO NOTHING` yerine "önce bak, yoksa ekle" yapsaydık 10 eşzamanlı yüklemede ne olurdu?
5. `code` ile `detail` alanlarının farkı nedir?
