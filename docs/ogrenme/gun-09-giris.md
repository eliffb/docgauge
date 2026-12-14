# Gün 9: Giriş

**Ne kurduk?** E-posta ve parola ile token alma (`POST /auth/login`), parola deneme saldırılarına karşı sınır ve hesap açma komutları.

## 1. Kimlik doğrulama ve yetkilendirme

- **Authentication:** Sen kimsin? (bugün)
- **Authorization:** Buna iznin var mı? (Gün 2 ve 6)

Başarısız kimlik doğrulama `401`, çok fazla deneme `429 Too Many Requests` döner.

## 2. Hash, şifreleme değildir

Şifrelenen veri anahtarla geri açılır. **Hash** tek yönlüdür, geri dönüşü yoktur. Parola hash'lenir: veritabanı çalınsa bile parolalar doğrudan okunamaz, biz de bilemeyiz.

| Kavram | Anlamı |
|---|---|
| **Salt** | Her parolaya eklenen rastgele değer. Aynı parolayı kullanan iki kişinin hash'i farklı olur, önceden hazırlanmış tablolar işe yaramaz. |
| **Yavaş hash** | SHA-256 saniyede milyarlarca kez hesaplanabilir, bu parola için kötüdür. **argon2** bilerek yavaştır ve bellek ister, GPU ile toplu denemeyi pahalı yapar. |

Bizde bir doğrulama geliştirme makinesinde yaklaşık 24 ms ve 19 MB bellek harcıyor. Kütüphanenin varsayılanı 64 MB; aynı anda 40 giriş 2,5 GB ederdi. Saldırgana karşı koyduğun önlem, sana karşı silah olmamalı.

**Rehash:** Ayarlar sonra güçlendirilirse eski hash'ler ancak kullanıcı giriş yaptığında yenilenebilir. Çünkü parolayı yalnızca o an biliyoruz.

Kod: [passwords.py](../../backend/app/modules/auth/passwords.py)

## 3. Hesabın varlığını belli etmemek

"Böyle bir kullanıcı yok" demek, saldırgana kimlerin üye olduğunu söyler (**user enumeration**). Bu yüzden her hatada aynı mesaj döner.

Mesaj yetmez. Hesap yoksa hash hesaplanmaz ve yanıt 24 ms **daha hızlı** gelir. Saldırgan süreyi ölçer: **timing attack**. Çözüm: hesap yoksa da sahte bir hash'e karşı doğrulama yapılır.

## 4. Rate limiting ve credential stuffing

| Saldırı | Sınır (15 dakikada) |
|---|---|
| Tek hesabın parolasını tahmin etmek | Hesap başına 10 hatalı deneme |
| Çok hesapta aynı parolayı denemek (**password spraying**) | Adres başına 100 |

**Credential stuffing**, başka sitelerden sızmış e-posta ve parola çiftlerini denemektir. Sınırın yanında, parolayı her sitede farklı kullanmak da bu yüzden önemlidir.

Sayaç Redis'te durur: hızlıdır ve `EXPIRE` ile süresi dolunca kendiliğinden silinir. Anahtarda e-postanın kendisi değil hash'i vardır.

**Bilinen bedel:** Biri bilerek 10 yanlış deneme yapıp senin hesabını 15 dakika kilitleyebilir. Alternatifler (CAPTCHA, ikinci faktör, e-posta ile açma) bu aşama için fazla.

Kod: [throttle.py](../../backend/app/modules/auth/throttle.py)

## 5. Race condition: önce say, sonra kontrol et

Akla ilk gelen sıra hatalıdır:

```
sayacı oku → 9, sınırın altında → parolayı kontrol et → yanlışsa sayacı artır
```

100 istek **aynı anda** gelirse hepsi 9 okur ve hepsi geçer. Bu hatanın adı **TOCTOU** (time of check to time of use).

Doğrusu: sayacı önce artır. Redis'in `INCR` komutu atomiktir, her istek farklı bir sayı alır. Testimiz 30 paralel denemeden tam 10'unun geçtiğini kontrol eder.

## 6. Fail open mı, fail closed mı?

Redis kapalıysa sayaç yok. İki seçenek:
- **Fail closed:** Kimse giremez. Güvenli ama bir yardımcı servisin arızası bütün sistemi durdurur.
- **Fail open:** Giriş sürer, sınır geçici olarak yoktur.

Biz fail open seçtik ve hatayı logluyoruz; argon2 denemeleri yine yavaşlatıyor. Bankada cevap farklı olabilirdi. Önemli olan seçimin bilinçli yapılmasıdır.

## 7. Yavaşlayan testin anlattığı hata

Testler geçti ama süre 5 saniyeden 54'e çıktı. Sebep: Redis kütüphanesi bağlanamayınca varsayılan olarak **10 kez daha** deniyor. Canlıda Redis kapansa her giriş onlarca saniye sürerdi.

Yeniden denemeyi kapattık, bağlantı süresini 1 saniyeye indirdik. Dersler:
- Geçen test yeterli değil, **süresine** de bak.
- Kütüphanelerin varsayılan retry ve timeout değerlerini bil. İstek içinde hızlı vazgeçmek, arka plan işinde ise ısrar etmek doğrudur.

Kod: [redis.py](../../backend/app/core/redis.py)

## 8. JWT'nin zayıf yanı

Token imzalıdır ve veritabanına sorulmadan doğrulanır, hızlıdır. Bedeli: süresi dolmadan **iptal edilemez**. Parolanı değiştirsen bile eski token çalışmaya devam eder. Bu yüzden süreyi 8 saatle sınırladık. Daha sıkı ihtiyaçta kısa ömürlü token ve refresh token ya da sunucuda tutulan oturum kullanılır.

## 9. Parolanın sızabileceği yerler

- **Komut geçmişi:** `create-user` parolayı seçenek olarak almaz, gizli şekilde sorar. Yoksa PowerShell geçmişine yazılırdı.
- **Log:** Giriş loglarında yalnızca `user_id` var. Parola `SecretStr` türündedir, yazdırılınca `****` görünür.
- **Hata yanıtı:** Geçersiz istekte gönderilen değer geri yazılmaz.

## Sırada ne var?

Arayüz gelince tarayıcı istekleri Next.js sunucusundan geçebilir. O zaman API herkesi **aynı adresten** geliyor görür ve adres sınırı herkesi birden kilitleyebilir. Gün 10'da gerçek adresi güvenli şekilde iletmemiz gerekecek.

## Kendini sına

1. Parola için SHA-256 neden uygun değil?
2. İki kullanıcının parolası aynıysa hash'leri neden farklı?
3. Aynı hata mesajını dönmek neden tek başına yetmez?
4. Sayacı parola kontrolünden sonra artırsak ne olurdu?
5. Fail open seçmenin bedeli ne?

## Mülakat cümlesi

> "Giriş sınırında sayacı parola kontrolünden önce atomik olarak artırdım, çünkü sonra artırınca paralel istekler sınırı birlikte aşabiliyor. Bunu 30 eşzamanlı denemeyle test ettim."
