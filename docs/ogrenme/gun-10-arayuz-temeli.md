# Gün 10: Arayüzün temeli

**Ne kurduk?** Next.js projesini, giriş ekranını ve tarayıcı ile API arasındaki güvenli katmanı.

## 1. React ve Next.js

- **React:** Arayüzü **component** denen parçalara böler. Veri değişince ekranı kendisi günceller.
- **Next.js:** React'in üzerine sayfa yönlendirme, sunucu kodu ve derleme ekler. `src/app/login/page.tsx` dosyası `/login` adresidir.

İki tür component var:

| | Server Component | Client Component (`"use client"`) |
|---|---|---|
| Nerede çalışır | Sunucuda | Tarayıcıda da |
| Ne yapabilir | Cookie okur, gizli anahtar kullanır | Tıklama, form, animasyon |
| Örnek | [user.ts](../../frontend/src/lib/user.ts) ile giriş kontrolü | [form.tsx](../../frontend/src/app/login/form.tsx) |

**Server Action:** Formun doğrudan çağırdığı sunucu fonksiyonu. Giriş böyle çalışır; token tarayıcıdaki koda hiç uğramaz.

## 2. Token nerede durmalı?

| Yer | Sorun |
|---|---|
| `localStorage` | Sayfadaki her JavaScript okur. **XSS** ile araya giren kod token'ı çalar. |
| `httpOnly` cookie | JavaScript okuyamaz. Tarayıcı isteklere kendisi ekler. |

**XSS** (Cross-Site Scripting): saldırganın kodunun senin sayfanda çalışması.

Cookie ayarları: `httpOnly` (JS okuyamaz), `secure` (yalnızca HTTPS), `sameSite` (başka siteden gelen isteklere eklenmez).

Kod: [session.ts](../../frontend/src/lib/session.ts)

## 3. Backend for Frontend (BFF)

Tarayıcı API ile doğrudan konuşmaz:

```
Tarayıcı ──cookie──> Next.js sunucusu ──Bearer token──> FastAPI
```

Next.js isteği alır, cookie'deki token'ı başlığa koyar ve iletir. İstek ve yanıt **stream** edilir; 50 MB dosya bellekte toplanmaz. Yalnızca listedeki başlıklar geçirilir (**allowlist**).

Kod: [route.ts](../../frontend/src/app/api/v1/%5B...path%5D/route.ts), karar: [ADR 5](../adr/0005-backend-for-frontend.md)

## 4. CSRF: cookie'nin bedeli

Cookie otomatik eklendiği için kötü bir site, senin tarayıcına bizim siteye `DELETE` isteği attırmayı deneyebilir. Adı **CSRF** (Cross-Site Request Forgery).

İki kat önlem: `SameSite=Lax` ve tarayıcının eklediği `Sec-Fetch-Site` başlığının kontrolü. Sayfadaki JavaScript bu başlığı değiştiremez.

## 5. Güven sınırı: istemci adresi

Giriş sınırı adrese göre de sayıyor. Ama artık API bütün kullanıcıları Next.js'in adresinden görüyor. Next.js gerçek adresi başlıkla iletiyor.

Sorun: başlığı **herkes** yazabilir. Bu yüzden API, başlığa yalnızca ortak bir gizli anahtar da gönderilmişse güvenir. Genel kural: istemciden gelen her başlık yalandan ibaret olabilir.

Kod: `get_client_address`, [deps.py](../../backend/app/api/deps.py)

## 6. Tipleri şemadan üretmek

FastAPI, **OpenAPI** şemasını kendisi üretir. Ondan TypeScript tipleri çıkarıyoruz:

```
Pydantic modeli → openapi.json → api-types.ts → arayüz kodu
```

API'de bir alanın adı değişirse arayüz **derlenmez**. Hata kullanıcıda değil, bilgisayarında çıkar. Şema güncellenmezse backend testi, tipler güncellenmezse CI hata verir.

## Kendini sına

1. Server Component ile Client Component farkı nedir?
2. `httpOnly` hangi saldırıya, `SameSite` hangisine karşı?
3. `X-Client-Address` başlığına neden doğrudan güvenmiyoruz?
4. API'de bir alan silinirse hata nerede ortaya çıkar?

## Mülakat cümlesi

> "Token'ı tarayıcıdaki JavaScript'e hiç vermedim. Next.js sunucusu onu httpOnly cookie'de tutuyor ve isteklere kendisi ekliyor; cookie'nin getirdiği CSRF riskine karşı SameSite ve Sec-Fetch-Site kontrolü var."
