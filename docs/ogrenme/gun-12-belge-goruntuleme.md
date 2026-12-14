# Gün 12: Belge görüntüleme

**Ne kurduk?** Orijinal sayfa solda, çıkarılan metin sağda. Projenin "kanıta dayalı" fikrinin ilk görünen hali: kullanıcı metni kaynağıyla karşılaştırabiliyor.

## 1. pdf.js

Tarayıcının kendi PDF görüntüleyicisini gömebilirdik, ama onu kontrol edemeyiz. M3'te alıntıyı sayfada **vurgulamak** istiyoruz. Bu yüzden Firefox'un da kullandığı **pdf.js** kütüphanesini (`react-pdf` ile) kullandık.

Her sayfa üç katmandır:
- **Canvas:** sayfanın resmi
- **Text layer:** resmin üstünde görünmez, seçilebilir metin
- **Annotation layer:** bağlantılar

Kod: [pdf-page.tsx](../../frontend/src/app/documents/%5Bid%5D/pdf-page.tsx)

## 2. Web Worker

JavaScript arayüzde tek iş parçacığında çalışır. PDF çözmek ağırdır, sayfa donardı. pdf.js bu işi **Web Worker**'da, yani ayrı bir iş parçacığında yapar.

Celery worker'ımızla fikir aynıdır: ağır işi, kullanıcıya cevap veren yerden ayır.

## 3. WebAssembly (wasm)

Tarayıcılar C/C++ gibi dillerden derlenmiş kodu da çalıştırabilir. Tarayıcı cihazların kullandığı JBIG2 ve JPEG 2000 görüntüleri pdf.js bununla açar. Bu dosyaları derleme sırasında paketten kopyalıyoruz; unutulsaydı **yalnızca bazı taranmış belgeler** boş görünürdü.

## 4. Dynamic import

pdf.js yalnızca belge sayfasında ve yalnızca tarayıcıda gerekir:

```ts
const PdfPage = dynamic(() => import("./pdf-page"), { ssr: false });
```

Böylece giriş ve liste sayfaları bu kodu indirmez. Buna **code splitting** denir.

## 5. Durumu adreste tutmak

Açık sayfa numarası React state'inde değil, adreste durur: `/documents/…?page=3`. Sayfa yenilense de kaybolmaz, bağlantı paylaşılabilir. M3'te kaynağa tıklamak tam olarak bu bağlantıyı açacak.

Adresten gelen değer de kullanıcı girdisidir: `?page=9999` veya `?page=abc` geçerli aralığa çekilir.

## 6. Eski sonuçları yenilemek

Parser veya OCR ayarı değişince eski belgeler eski metinle kalır. Her işin **config hash**'i (Gün 4) kayıtlı olduğu için sistem bunu fark eder: belge `outdated` görünür ve "Process again" çıkar. Yeni metin hazır olana kadar eskisi yerinde durur.

## Kendini sına

1. PDF neden doğrudan `iframe` ile gösterilmedi?
2. Web Worker ile Celery worker'ın ortak fikri nedir?
3. Sayfa numarası state'te dursaydı ne kaybederdik?
4. Sistem bir belgenin eskidiğini nereden biliyor?
