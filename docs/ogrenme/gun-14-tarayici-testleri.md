# Gün 14: Tarayıcı testleri ve sürüm

**Ne kurduk?** Gerçek bir tarayıcıyı kullanan testler ve tamamlanmış CI. M1 (belge yükleme ve işleme) burada bitiyor.

## 1. Playwright

Testler gerçek Chromium'u açar, yazar, tıklar, sonucu okur. Öğeleri kullanıcının gördüğü gibi bulur:

```ts
await page.getByRole("button", { name: "Sign in" }).click();
```

CSS sınıfıyla (`.btn-42`) arasaydık tasarım değişince test bozulurdu.

**Auto-waiting:** `expect(...).toBeVisible()` öğe görünene kadar bekler. Elle `sleep` yazılmaz.

Kod: [app.spec.ts](../../frontend/e2e/app.spec.ts)

## 2. Test verisini testin üretmesi

Taranmış PDF'i tarayıcının kendisine ürettiriyoruz: metni ekrana yaz → ekran görüntüsü al → görüntüyü PDF olarak yazdır. Sonuçta içinde metin olmayan gerçek bir "tarama" var. Repoya ikili dosya koymadık ve ne beklediğimizi tam biliyoruz.

## 3. Hangi test neyi yakaladı?

| Hata | Yakalayan |
|---|---|
| Büyük dosyada arayüzün takılması | Tarayıcı testi |
| Redis kapalıyken girişin çok yavaşlaması | Test süresinin uzaması |
| Docling'in eksik bağımlılıkları | Gerçek container'da deneme |

Üçünü de unit testler göremezdi. Her katmanın yakaladığı hata farklıdır.

## 4. CI'ın son hali

| İş | Ne yapar |
|---|---|
| `backend` | Lint, tip, unit ve integration testleri |
| `frontend` | Tiplerin güncelliği, lint, derleme |
| `e2e` | Bütün sistem: worker öldürme, Redis kapatma, tarayıcı |
| `Docling` | Yalnızca ilgili dosyalar değişince; imajı büyük |

Her şeyi her seferinde çalıştırmak yerine pahalı işi **path filter** ile sınırladık.

## 5. Sürüm numarası (SemVer)

`v0.1.0` = **major.minor.patch**
- patch: hata düzeltmesi
- minor: yeni özellik, eskisi bozulmaz
- major: uyumsuz değişiklik
- `0.x`: henüz kararlı değil, her şey değişebilir

Git **tag**'i bir commit'e verilen kalıcı isimdir.

## M1'de ne öğrendin?

Bir PDF'in yolculuğunu baştan sona anlatabiliyor musun?

> Tarayıcı → Next.js (cookie'den token) → FastAPI (yetki, boyut, checksum) → dosya + iş satırı → Redis mesajı → worker (claim, lease) → parser veya OCR → tek transaction'da sayfalar → arayüz polling ile `Ready` görür.

Her okta "burada bir şey bozulursa ne olur?" sorusunu cevapla. Mülakatta sorulacak olan tam olarak budur.

## Kendini sına

1. `getByRole` neden CSS seçicisinden iyi?
2. Taranmış test PDF'ini nasıl üretiyoruz?
3. Docling testi neden her push'ta çalışmıyor?
4. `0.1.0` ile `1.0.0` arasındaki fark ne anlatır?
