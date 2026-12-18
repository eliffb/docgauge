# Gün 28: Sahte modelle uçtan uca test ve v0.3.0

M3'ün son günü. Chat, gerçek bir model olmadan da baştan sona test ediliyor ve sürüm 0.3.0 hazırlanıyor.

## 1. Neden sahte model?

Uçtan uca (**end-to-end, e2e**) test, sistemi bir kullanıcının kullandığı gibi dener: tarayıcı açılır, PDF yüklenir, soru sorulur, kaynağa tıklanır. CI'da gerçek bir dil modeli çalıştırmak üç sebepten kötü:

- **Yavaş ve ağır:** GitHub'ın sunucularında GPU yok; 8B'lik bir model CPU'da bir cevabı dakikalarca yazar.
- **Belirlenimci değil (nondeterministic):** aynı soruya her seferinde biraz farklı cevap verir. Test "cevap şu cümleyi içeriyor mu?" diye kontrol edemez.
- **Para ve sır:** Claude kullansak her CI çalışması para tutar ve API anahtarı CI'a girmek zorunda kalır.

Çözüm, bir **test double**: gerçek bileşenin yerine geçen, aynı sözleşmeye (`LLMProvider`) uyan sahte bir parça. Gün 22'de `FakeLLMProvider` yazmıştık; soruyu geri yansıtıyordu. Bugün ona ikinci bir davranış verdik:

- Model adı `cite` ise, prompt'taki ilk kaynağın (S1) ilk tam cümlesini alıp bizim formatımızda cevap yazıyor:

```
From the documents: Kira sözleşmesinin fesih bildirimi ... yapılır. [S1]
---
[S1] "Kira sözleşmesinin fesih bildirimi ... yapılır."
```

Böylece aramadan, kaynak doğrulamaya, akışa, kaydetmeye, ekrana ve PDF'te alıntının işaretlenmesine kadar **bütün yol** çalışıyor; eksik olan yalnızca modelin kendisi. Modelin kalitesini ayrı ölçüyoruz (Gün 26, `dataset answer`).

## 2. Test, ayar dosyasıyla açılıyor

e2e yığını `docker-compose.e2e.yml` ile ayrı bir proje olarak kalkıyor. Sahte model bir kod değişikliğiyle değil, **ayarla** geliyor:

```yaml
DOCGAUGE_LLM_MODELS: '[{"id":"fake","label":"Fake model","provider":"fake","model":"cite","vision":true}]'
```

M3'ün çıkış kriteri "provider değişikliği yalnızca konfigürasyonla yapılıyor" idi; e2e testi bunu da kanıtlıyor. `vision: true` sayesinde "Show the pages" kutusu da çıkıyor ve sayfa resmi sunucuda gerçekten çiziliyor.

## 3. Chat e2e testi ne kontrol ediyor?

`frontend/e2e/app.spec.ts`, son test:

1. Benzersiz bir cümle içeren PDF yüklenir ve "Ready" olması beklenir.
2. Chat'te soru sorulur. Cevap **kaynaklarıyla birlikte** gelir; kartta "Quote found in the document" yazar.
3. Adres `?c=<id>` olur.
4. `S1`'e tıklanır: sağda sayfa açılır, alıntı sarıyla işaretlenir (`<mark>`).
5. Sayfa yenilenir: konuşma yerinde durur.
6. "Show the pages" açılıp tekrar sorulur: cevabın altında "N pages as images" yazar. Sayı sabit değil: veritabanında önceki koşulardan kalan PDF'ler de kaynak olabiliyor, test yalnızca resim gönderildiğini kontrol ediyor.
7. Konuşma silinir.

**İlk koşuda yakalanan hata.** PDF'teki cümle sayfada iki satıra bölünmüştü. Sahte model cümleyi satır sonunda kesiyordu, yani alıntı yarımdı ("…fd0e9460 gün"). Birim testler bunu görmedi, çünkü onların metinleri tek satırdı. Düzeltme: sahte model artık cümleyi satırlar boyunca topluyor, ama paragraf boşluğunda duruyor. Bunun için bir birim testi eklendi. e2e testinin değeri tam olarak bu: parçalar ayrı ayrı doğru, birlikte değil.

Her adım, kullanıcının gördüğü şeyle kontrol ediliyor: **rol ve erişilebilir isim** (`getByRole("article", { name: "Answer" })`). Bu hem testi CSS değişikliklerine dayanıklı yapıyor hem de ekran okuyucuların aynı isimleri gördüğünü garanti ediyor.

## 4. Test piramidi

Bu projede testler katman katman:

| Katman | Örnek | Hız | Kaç tane |
|---|---|---|---|
| Birim (unit) | `tidy`, `findQuote`, `parse_answer` | milisaniye | çok |
| Entegrasyon | Chat API, gerçek Postgres ile | saniye | orta |
| Uçtan uca | Tarayıcı + bütün yığın | dakika | az |

Buna **test piramidi** denir: altta çok sayıda hızlı test, üstte az sayıda yavaş ama gerçekçi test. Bir hata en alttaki uygun katmanda yakalanmalı; e2e yalnızca parçaların birlikte çalıştığını gösterir.

## 5. Sürüm numarası: SemVer

`0.3.0` bir **Semantic Versioning** (SemVer) numarası: `MAJOR.MINOR.PATCH`.

- **PATCH** (0.3.1): yalnızca hata düzeltmesi.
- **MINOR** (0.4.0): geriye uyumlu yeni özellik.
- **MAJOR** (1.0.0): uyumu bozan değişiklik.

`0.x` sürümleri "henüz kararlı değil" demektir: API her an değişebilir. Bu projede her kilometre taşı bir minor sürüm: M1 `0.1`, M2 `0.2`, M3 `0.3`.

Sürüm numarası üç yerde aynı olmalı: `backend/pyproject.toml`, API'nin bildirdiği sürüm (`app/main.py`, `/docs` sayfası) ve `frontend/package.json`. Bir test, API sürümünün `pyproject.toml` ile aynı olduğunu kontrol ediyor; ikisini değiştirmeyi unutursak test kırılıyor.

## 6. Git etiketi (tag)

Bir **tag**, bir commit'e verilen kalıcı isimdir: `v0.3.0` her zaman aynı kodu gösterir. Branch'ler ilerler, tag'ler sabit kalır. Böylece "v0.3.0'daki ölçüm sonuçları" dendiğinde kodun hangisi olduğu kesin bilinir; ölçüm raporlarındaki commit numarası da aynı amaca hizmet ediyor.

## Kendin dene

```powershell
$files = "-f", "docker-compose.yml", "-f", "docker-compose.e2e.yml"
docker compose @files up -d --build
cd frontend
npx playwright test -g "an answer comes with its sources"
cd ..
docker compose @files down -v
```

1. Test geçti mi? `npx playwright show-trace` ile başarısız bir testin adım adım kaydını açabilirsin.
2. `docker-compose.e2e.yml` içinde `"model":"cite"` yerine `"model":"echo"` yaz ve testi tekrar çalıştır. Hangi adımda kırılıyor, neden?

## Sorular

1. e2e testinde neden gerçek bir dil modeli kullanmıyoruz? Üç sebep say.
2. Test double ne demek? Sahte modelimiz hangi sözleşmeye uyuyor?
3. Sahte modelle e2e testi neyi kanıtlar, neyi kanıtlamaz? Modelin kalitesini nerede ölçüyoruz?
4. Test piramidinde e2e testleri neden az sayıda tutulur?
5. `0.3.0`'dan sonra yalnızca bir hata düzeltirsek sürüm ne olur? Yeni bir özellik eklersek?
6. Tag ile branch arasındaki fark ne?
