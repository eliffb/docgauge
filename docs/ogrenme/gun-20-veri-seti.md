# Gün 20: İlk küçük veri seti

**Ne kurduk?** 5 herkese açık belge üzerine 40 soruluk bir ölçüm seti. Her sorunun cevabı ve cevabın hangi sayfada yazdığı belli. Bir de bu seti indiren ve doğrulayan komutlar.

Kod: [dataset.py](../../backend/app/modules/evaluation/dataset.py), [sources.py](../../backend/app/modules/evaluation/sources.py), [cli.py](../../backend/app/cli.py). Veri: [datasets/mini](../../datasets/mini/), açıklaması [datasets/README.md](../../datasets/README.md).

## 1. Neden veri seti?

Şimdiye kadar ayarları 14 soruyla, gözle karşılaştırdık. Sonuç hep "henüz karar veremeyiz" oldu (Gün 17 ve 18). Ölçmeden "bu daha iyi" demek tahmin etmektir.

Veri seti, cevabını önceden bildiğimiz sorulardır. Buna **ground truth** (doğru kabul edilen cevap) denir. Sistem bir soruyu cevapladığında, doğru sayfayı bulup bulmadığını artık bir program sayabilir. Gün 21'de bunu yapacağız: "Doğru sayfa ilk 5 sonuçta mı?" (Recall@5).

## 2. Belgeleri nasıl seçtik?

| Belge | Dil | Neyi sınıyor? |
|---|---|---|
| KVKK, Resmî Gazete 2016 | Türkçe | **Taranmış**: metin katmanı yok, her sayfa OCR'dan geçiyor. Taranmış bir tablo da var. |
| Tüketicinin Korunması Hakkında Kanun | Türkçe | Uzun hukuk metni, değişiklik dipnotları |
| Belediye Gelirleri Kanunu | Türkçe | Tutarlı tarife tabloları |
| NIST AI RMF 1.0 | İngilizce | Birkaç sayfaya yayılan tablolar |
| NIST CSF 2.0 | İngilizce | Kimlik kodlu tablolar (GV.SC, RS.MA-02) |

Seçerken üç şeye baktık:

1. **Lisans.** Belgeyi kullanma hakkımız olmalı. Resmî Gazete'de yayımlanan kanunlar FSEK'in 31. maddesine göre serbestçe çoğaltılabilir. ABD federal kurumlarının (NIST gibi) eserleri ABD'de telif korumasında değildir. TÜİK bültenlerini de düşündük ama kullanım koşulları açık değildi, bu yüzden almadık.
2. **Çeşitlilik.** Taranmış ve metinli, Türkçe ve İngilizce, düz metin ve tablo. Projenin zor kısımlarının hepsi ölçülsün.
3. **Değişmezlik.** Resmî Gazete'deki bir sayı yayımlandıktan sonra değişmez. mevzuat.gov.tr'deki metin ise kanun değiştikçe güncellenir. Bunu bir sonraki bölümdeki sağlama toplamı yakalıyor.

## 3. PDF'ler neden repoda değil? Sağlama toplamı

PDF'leri repoya koymak hem lisans açısından riskli hem de depoyu şişirir (KVKK taraması tek başına 14 MB). Onun yerine her belge için adresi ve **SHA-256 sağlama toplamını** (checksum) yazıyoruz.

SHA-256, bir dosyadan 64 karakterlik bir "parmak izi" üretir. Dosyada tek bir bayt değişse parmak izi tamamen değişir. İndirme komutu dosyayı indirip parmak izini hesaplıyor:

- Aynıysa: herkes **aynı dosyayla** çalışıyor, sonuçlar karşılaştırılabilir.
- Farklıysa: komut durur ve "the file at the source has changed" der. Çünkü sorular eski dosyaya göre yazıldı; yeni dosyada sayfalar kaymış olabilir. Sessizce devam etmek ölçümü bozardı.

Buna **tekrar üretilebilirlik** (reproducibility) denir: başka biri aynı komutla aynı sonucu alabilmeli.

## 4. Kanıt neden "sayfa + alıntı"?

Her sorunun kanıtı şöyle:

```json
{"document": "tr-tuketici", "page": 10, "quote": "cezai şart ödemeksizin tüketici kredisi sözleşmesinden cayma hakkına sahiptir"}
```

Neden "şu parça (chunk) doğru" demedik? Çünkü parçalar ayarlara bağlı. Gün 21'de farklı ayarları karşılaştıracağız; her ayar başka parçalar üretir. Sayfa numarası ise hiç değişmez. Bir arama sonucu, kapsadığı sayfalardan biri kanıt sayfasıysa "isabet" sayılır.

Alıntı ne işe yarıyor? Sayfa numarasını yanlış yazmışsak bunu yakalıyor.

## 5. Alıntıyı makine kontrol ediyor

`dataset check` komutu her alıntının o sayfada gerçekten geçtiğine bakıyor. Önemli ayrıntı: sayfayı **işçinin (worker) okuduğu gibi** okuyor, OCR dahil.

Neden PDF'e gözle bakmak yetmiyor? Taranmış KVKK'da insan gözü "açık" kelimesini görür ama OCR bir yerde "agik" okumuş. Arama sistemi OCR'ın okuduğunu görür. Alıntı OCR metninde yoksa, arama o sayfayı bulamadığında suç aramanın mı OCR'ın mı, anlayamayız.

Karşılaştırmadan önce okurun fark etmeyeceği farklar siliniyor:

| Fark | Örnek |
|---|---|
| Satır sonları ve fazla boşluk | `kişisel\n  veri` = `kişisel veri` |
| Satır sonunda bölünmüş kelime | `gerek-\nli` = `gerekli` |
| Kelimenin kendi tiresi | `well-\nknown` = `well-known` |
| Türkçe büyük harf | `İ` → `i`, `I` → `ı` |
| Tipografik tırnak ve tireler | `“ ”` → `" "`, `–` → `-` |

Ama `ılgili` ile `ilgili` aynı sayılmıyor: Türkçede bunlar farklı harfler. Testte bu da var.

## 6. Soru tipleri ve cevapsız sorular

| Tip | Sayı | Örnek |
|---|---|---|
| `fact` | 14 | Kişisel Verileri Koruma Kurulu kaç üyeden oluşur? |
| `numeric` | 5 | Sabit faizli konut kredisinde erken ödeme tazminatı en fazla ne kadar? |
| `table` | 7 | Büyükbaş hayvan kesim harcı ne kadar? |
| `multi_page` | 6 | Cevabın yarısı bir sayfada, yarısı başka sayfada |
| `unanswerable` | 8 | KVKK'ya göre veri ihlali kaç saat içinde bildirilmeli? |

**Cevapsız sorular** (%20) en önemlileri. Gün 19'da gördük: anlam araması ilgisiz soruya bile "en yakın" bir şey getirir. M3'te dil modeli bu ilgisiz parçalardan cevap uydurursa buna **halüsinasyon** denir. İyi bir sistem "belgelerde bu bilgi yok" demeli. Buna **çekimserlik** (abstention) denir. Ölçemediğimiz şeyi iyileştiremeyiz.

Tuzaklar bilerek seçildi. Örneğin KVKK ihlalin "en kısa sürede" bildirilmesini söyler; bilinen "72 saat" ise sonradan çıkan bir Kurul kararından gelir. Ezberden cevap veren model burada yanılır.

**Dil karışık sorular:** 5 soru belgenin dilinden farklı dilde soruluyor ("Where is the headquarters of the Turkish Personal Data Protection Authority?"). bge-m3'ü bunu yapabildiği için seçmiştik (Gün 16). Artık ölçebileceğiz.

## 7. dev ve test ayrımı

Bütün sorular `dev` bölümünde. Neden önemli?

Ayarları bir soru setine bakarak seçersen, o sete **uyum sağlarsın** (overfitting). Aynı setteki başarı sonra gerçeği göstermez; sınav sorularını önceden görüp çalışmak gibi. Bu yüzden:

- **dev:** ayar seçmek için. Serbestçe bakılır.
- **test:** yalnızca son ölçüm için. Ayar seçerken hiç bakılmaz.

Bu 40 soru ayar seçmek için var, yani hepsi `dev`. M4'teki büyük setin bir kısmı `test` olacak.

## 8. 40 soru az mı?

Evet. 40 soruda bir soru, sonucu 2,5 puan oynatır. "Hibrit %80, dense %77,5" farkı tek bir sorudur, gürültü olabilir. Gün 21'de sonuçları bu bilinçle okuyacağız: küçük farklara karar bağlamayacağız. Planda M4 için 150 soru ve güven aralıkları var.

## 9. Kim yazdı bu soruları?

Dürüst cevap: soruların taslağını bir dil modelinin yardımıyla, çıkarılan sayfa metinlerinden yazdık. Alıntıları makine doğruladı. Ama "soru anlamlı mı, cevap doğru ve eksiksiz mi?" sorusunu makine kontrol edemez.

Bu yüzden her sorunun bir `status` alanı var. Hepsi şu an `draft`. Bir insan belgeyle karşılaştırınca `verified` olur. Plan bunu açıkça istiyor: "LLM ile taslak üretilebilir, ama her soru elle doğrulanır ve bu yazılır."

## 10. Küçük teknik ayrıntılar

- **JSON Lines (`.jsonl`):** Her satır ayrı bir JSON nesnesi. Bir soru eklemek bir satır eklemektir; git farkında hangi sorunun değiştiği hemen görülür.
- **`extra="forbid"`:** Alan adında yazım hatası (`"answr"`) varsa yükleme hata verir. Yoksa alan sessizce yok sayılırdı ve cevap kaybolurdu.
- **Satır numaralı hata:** "questions.jsonl, line 2: ..." Bozuk soruyu aramak zorunda kalmazsın.
- **İndirmede `.part` dosyası:** Dosya önce geçici bir ada iniyor, parmak izi doğruysa asıl adını alıyor. Yarım kalan indirme hiçbir zaman doğru dosya gibi görünmez.
- **OCR önbelleği:** Taranmış sayfaları okumak yavaş. Okunan metinler dosya parmak izi ve ayrıştırıcı sürümüyle birlikte saklanıyor; ikisinden biri değişirse yeniden okunuyor.

## Kendin dene

Belgeleri indir ve kontrol et (ilk sefer biraz sürer):

```powershell
cd backend
uv run python -m app.cli dataset download ../datasets/mini
cd ..
docker compose run --rm --no-deps -v ./datasets:/datasets worker python -m app.cli dataset pages /datasets/mini
```

Sayfa metinleri `datasets/.cache/mini/pages/` altında. Sonra **soruları gözden geçir**, en değerli iş bu:

1. [questions.jsonl](../../datasets/mini/questions.jsonl) dosyasını aç.
2. Her soru için PDF'te (ya da sayfa metninde) kanıt sayfasına bak. Cevap doğru ve eksiksiz mi? Soru açık mı?
3. Uygunsa `"status": "draft"` değerini `"verified"` yap. Değilse bana söyle, birlikte düzeltelim.
4. Kontrol için: `docker compose run --rm --no-deps -v ./datasets:/datasets worker python -m app.cli dataset check /datasets/mini`

## Sorular

1. Ground truth nedir? Neden ayarları onsuz seçemeyiz?
2. Kanıtı neden parça (chunk) değil sayfa olarak tutuyoruz?
3. Sağlama toplamı neyi garanti eder? Tutmazsa neden devam etmiyoruz?
4. Alıntıyı neden PDF'in görüntüsüyle değil OCR metniyle karşılaştırıyoruz?
5. Cevapsız sorular neyi ölçmek için var?
6. dev ve test ayrımı neden gerekli? Overfitting nedir?
7. 40 soruda %2,5'lik bir fark neden karar için yetmez?
