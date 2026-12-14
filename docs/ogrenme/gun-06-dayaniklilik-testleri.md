# Gün 6: Dayanıklılık testleri

**Ne kurduk?** Eksik endpoint'leri (sayfalar, dosya, yeniden işleme, iş durumu) ekledik. Daha önce elle denediğimiz "worker ölürse", "Redis kapanırsa" senaryolarını tekrar çalıştırılabilir testlere çevirdik.

## 1. Kendi kendini güncelleyen yetki testi

Yetki açıklarının klasik nedeni unutkanlıktır: yeni endpoint eklenir, sahiplik kontrolü unutulur. Bu açığın adı **IDOR** veya **BOLA**'dır (Broken Object Level Authorization) ve OWASP API güvenlik listesinin ilk sırasındadır.

Testimiz endpoint listesini elle tutmaz, uygulamanın **OpenAPI** şemasından okur. Her endpoint için sırayla:

1. token yok → `401`
2. başka kullanıcı → `404`, hiç var olmayan ID ile **birebir aynı** yanıt
3. sahibi → başarılı

Üçüncü adım önemli: o olmasa, her isteğe 404 dönen bozuk bir API de testi geçerdi.

Kod: [test_isolation.py](../../backend/tests/integration/test_isolation.py)

## 2. Testi test etmek (mutation testing)

Geçen bir test, gerçekten bir şey kontrol ettiğini kanıtlamaz. Bunu anlamanın yolu kodu **bilerek bozmak**:

| Bozduğumuz şey | Sonuç |
|---|---|
| İş sorgusundan kullanıcı filtresini çıkardık | İzolasyon testi hata verdi |
| Bağlantıyı yanıttan sonra kapattık | Bağlantı testi hata verdi |
| `status = 'failed'` koşulunu sildik | Eşzamanlılık testi hata verdi |

Bunu otomatik yapan araçlar da var (`mutmut`). Biz en kritik yerlerde elle yaptık.

## 3. 409 Conflict ve koşullu güncelleme

`POST /documents/{id}/process` yalnızca başarısız belge için anlamlıdır. İstek geçerli ama kaynağın **durumu** uygun değilse yanıt `409`'dur.

Butona on kez basılırsa? Gün 5'teki desenin aynısı:

```sql
UPDATE documents SET status = 'uploaded'
WHERE id = :id AND status = 'failed' RETURNING id
```

Yalnızca bir istek satır alır, diğer dokuzu `409` görür. Bu kalıbın genel adı **compare-and-set**. Eski iş silinmez, geçmiş olarak kalır.

## 4. HTTP Range: dosyayı parça parça okumak

Tarayıcıdaki PDF görüntüleyici 200 sayfalık dosyanın 150. sayfası için hepsini indirmek istemez:

```
Range: bytes=0-4        →  206 Partial Content, yalnızca 5 bayt
```

Güvenlik için iki header:
- `X-Content-Type-Options: nosniff`: tarayıcı içeriğin türünü tahmin etmeye kalkmaz. Yoksa PDF diye yüklenmiş bir dosya web sayfası gibi çalıştırılabilirdi.
- `Cache-Control: private`: aradaki ortak önbellekler (CDN, proxy) dosyayı saklamaz.

Kod: [documents.py](../../backend/app/api/v1/documents.py)

## 5. Connection pool ve sinsi bir sorun

Veritabanı bağlantısı açmak pahalıdır, bu yüzden birkaç bağlantı açık tutulur ve paylaşılır: **connection pool**. SQLAlchemy'de varsayılan 5, yoğunlukta 10 tane daha.

Sorun: FastAPI, `yield` kullanan bağımlılıkları normalde yanıt **tamamen gönderildikten sonra** kapatır. Yavaş interneti olan biri 50 MB'ı 3 dakikada indirirse, bağlantı 3 dakika boşuna tutulur. Böyle 15 kişi bütün API'yi kilitler.

Çözüm: `Depends(get_db, scope="function")`. Bağlantı, yanıt gönderilmeden **önce** bırakılır. Bu tür hatalar geliştirirken görünmez, canlıda ortaya çıkar.

Kod: [deps.py](../../backend/app/api/deps.py)

## 6. Fault injection: hatayı bilerek üretmek

Dayanıklılığı kanıtlamanın yolu sistemi bozup izlemektir. Netflix'in **chaos engineering** yaklaşımının küçük hali.

Zorluk: 100 sayfa milisaniyeler içinde işleniyor. Worker'ı tam ortasında nasıl öldüreceğiz? "0,2 saniye bekle, sonra öldür" bazen tutar, bazen tutmaz.

Çözüm: test, sayfa tablosuna kilit koyar:

```sql
LOCK TABLE document_pages IN SHARE MODE;
```

Bu modda okumak serbest, yazmak beklemededir. Worker metni çıkarır, kaydederken takılır. Test bunu `pg_locks` tablosunda görür, o anda `SIGKILL` gönderir. Zamanlama artık şansa bağlı değil.

`SIGTERM` "lütfen kapan" demektir, program toparlanabilir. `SIGKILL` sormaz. Elektrik kesintisine en çok ikincisi benzer.

Kod: [test_pipeline.py](../../backend/e2e/test_pipeline.py)

## 7. Ölen makinenin bıraktığı kilit

Worker transaction ortasında **makinesiyle birlikte** yok olursa PostgreSQL'e "ben gittim" mesajı ulaşmaz. TCP sessiz bir bağlantının koptuğunu varsayılan ayarlarla ancak saatler sonra anlar. Bu sürede iş satırı kilitli kalır ve sweeper da onu kurtaramaz.

Önlem tek ayar: `idle_in_transaction_session_timeout=60s`. Transaction açıp 60 saniye hiçbir şey yapmayan oturumu PostgreSQL kapatır. Bu durumu testle üretmedik; ayarın etkin olduğunu doğruladık.

Kod: [session.py](../../backend/app/db/session.py)

## Kendini sına

1. Neden `403` değil `404` dönüyoruz?
2. İzolasyon testinde sahibin isteklerini de denemesek hangi hatayı kaçırırdık?
3. `409` ile `422` arasındaki fark ne?
4. Dosya indirme neden veritabanı bağlantılarını tüketebilirdi?
5. `sleep(0.2)` sonrası worker öldüren bir test neden kötü?

## Mülakat cümlesi

> "Yetki testim endpoint'leri OpenAPI şemasından okuyor. Yeni bir endpoint eklendiğinde sahiplik kontrolü unutulursa CI hata veriyor. Testin işe yaradığını, kontrolü bilerek silip testin hata verdiğini görerek doğruladım."
