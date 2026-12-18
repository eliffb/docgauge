# Gün 33: LLM judge ve kalibrasyon

Gün 29'da cevapları **cevap anahtarlarıyla** (answer keys) puanladık: doğru bir cevapta mutlaka
bulunması gereken parçalar (bir sayı, bir isim). Bu yöntem hızlı ve belirlenimci, ama üç şeyi
göremiyor:

- Anahtarı içeren ama yanlış bir cevabı: "9 değil, 7 üye" içinde `9` geçiyor.
- Yarım bir cevabı: iki koşulun yalnızca birini söyleyen cevap.
- Anahtarı olmayan açık uçlu bir soruyu.

Bugün cevabın tamamını okuyan bir **judge** (hakem) model ekledik. Ama judge da bir ölçüm
aracı: güvenmeden önce onu ölçmek gerekiyor.

## 1. LLM-as-a-judge

Bir dil modeline soruyu, **referans cevabı** ve puanlanacak cevabı veriyoruz. Model üç
karardan birini veriyor: `correct`, `partial`, `incorrect`
([judge-v1.txt](../../backend/app/modules/answering/prompts/judge-v1.txt)).

Prompt'taki önemli kararlar:

- **"Referans doğrudur, kendi bilgini kullanma."** Judge soruyu kendisi cevaplamaya kalkarsa iki
  metni karşılaştırmak yerine kendi bildiğiyle puanlar. Kendi bildiği yanlış olabilir.
- **Önce gerekçe, sonra karar:** `{"reason": ..., "verdict": ...}`. Model yazarken düşünür.
  Kararı gerekçeden sonra yazınca, karar gerekçeye dayanmış oluyor. Bu, chain of thought'un
  küçük bir hâli.
- **Stil, uzunluk ve dil puanlanmıyor.** Yalnızca içerik puanlanıyor.
- `[S1]` işaretleri judge'a gösterilmiyor: "1" bir sayı gibi okunabilir.

Kod: [judge.py](../../backend/app/modules/evaluation/judge.py)

### Çıktıyı okumak (parsing)

Küçük modeller JSON'un etrafına metin ekleyebilir. Kural: önce JSON aranıyor, yoksa tek bir
karar kelimesi. "correct, or rather partial" gibi iki farklı karar içeren bir çıktı **hata**
sayılıyor. Tahmin yürütmek, ölçüme fark edilmeyen bir gürültü katardı. Hatalar bir sonraki
çalıştırmada yeniden soruluyor.

## 2. Judge'ın kendi yanlılıkları

- **Self-preference (kendini kayırma):** Bir model, kendi üslubunda yazılmış cevapları daha iyi
  bulma eğiliminde. Bu yüzden judge, mümkünse puanladığı modelden farklı bir aileden seçilir.
  Komut, bir model kendi cevaplarını puanlıyorsa uyarı veriyor.
- **Uzunluk ve özgüven:** Uzun ve kendinden emin cevaplar daha doğru görünür. Referans cevabı
  vermek bu etkiyi azaltıyor, ama tamamen ortadan kaldırmıyor.

## 3. Kalibrasyon: altın standart (ground truth) bir insandır

Judge'a güvenebilmek için aynı cevapları bir insan da puanlıyor ve iki sonuç karşılaştırılıyor.

1. `dataset labels`: 50 cevabı sabit bir tohumla (seed) rastgele seçiyor. Aynı seed hep aynı 50
   cevabı verir. Her satırda boş bir `human` alanı var.
2. Etiketleyen kişi judge'ın kararlarını **görmeden** puanlıyor. Görürse onlardan etkilenir;
   buna **anchoring** (çapalanma) denir.
3. `dataset calibrate`: iki puanlamayı karşılaştırıyor.

Etiket dosyası bir emek ürünü. Bu yüzden komut var olan bir dosyanın üzerine yazmayı reddediyor.

## 4. Cohen's kappa: neden basit uyum oranı yetmez?

Cevapların %90'ı doğruysa, her şeye "doğru" diyen tembel bir judge bile insanla %90 uyuşur.
Uyum oranı yüksek görünür ama judge hiçbir şey ölçmüyordur.

**Kappa**, şans eseri beklenen uyumu çıkarıyor:

```
kappa = (gözlenen uyum - şansla beklenen uyum) / (1 - şansla beklenen uyum)
```

Şansla beklenen uyum, iki puanlayıcının etiket oranlarından hesaplanıyor. İnsan %90 "doğru",
judge %85 "doğru" diyorsa, rastgele seçen iki kişi `0,9 × 0,85 + 0,1 × 0,15 = %78` oranında
uyuşur.

| kappa | Anlamı (Landis ve Koch) |
|---|---|
| < 0 | şanstan kötü |
| 0 - 0,4 | zayıf, orta |
| 0,4 - 0,6 | orta |
| 0,6 - 0,8 | **güçlü (substantial)** |
| 0,8 - 1 | neredeyse tam |

Testteki örnek: 20 cevabın 18'inde uyum var (%90), ama kappa 0,5'in altında.

Kod: [stats.py](../../backend/app/modules/evaluation/stats.py) (`kappa`, `agreement`)

## 5. Kural: aralığın alt ucu

50 cevapla ölçülen bir kappa'nın güven aralığı geniş, örneğin 0,55 ile 0,85 arası. Kural şu:
**aralığın tamamı** 0,6'nın üstündeyse judge ana metrik olabilir. Değilse cevap anahtarları ana
metrik olarak kalıyor ve judge yanında raporlanıyor. Az veriyle karar verirken hata, güvenmeme
tarafında yapılıyor.

İki ayrı kappa hesaplanıyor: üç kararlı (`correct`/`partial`/`incorrect`) ve "doğru mu, değil
mi". Ana metrik ikincisi, çünkü paylarda yalnızca `correct` doğru sayılıyor. `partial` ise
insanla judge'ın sınırı nereye çektiğini görmek için tutuluyor.

## 6. Bir ölçüm aracını ölçmek

Bugünün dersi şu: **Her ölçüm aracı (metrik, judge, test) kendisi de ölçülmeli.** Cevap
anahtarlarıyla judge'ın uyumu da raporlanıyor, ama bu kalibrasyon sayılmaz. İkisi de birer
ölçüm; altın standart yalnızca insan etiketi.

## Kendin dene

```powershell
cd backend
.venv/Scripts/python -m pytest tests/unit/test_judge.py -v
```

Sonra etiket dosyasını aç:
[experiments/labels/mini-v2-llama3.jsonl](../../experiments/labels/mini-v2-llama3.jsonl). Her
satırda `question`, `reference` ve `text` (modelin cevabı) var. `human` alanına `correct`,
`partial` veya `incorrect` yaz.

## Sorular

1. Cevap anahtarlarının göremediği üç durum nedir?
2. Judge'a neden referans cevap veriliyor ve "kendi bilgini kullanma" deniyor?
3. JSON'da gerekçenin karardan önce gelmesinin faydası ne olabilir?
4. %90 uyum neden iyi bir judge olduğunu göstermez? Kappa bunu nasıl düzeltir?
5. Etiketleyen kişi neden judge'ın kararlarını görmemeli?
6. Kural neden kappa'nın kendisine değil, aralığının alt ucuna bakıyor?
7. Judge'ın prompt'u değişirse kalibrasyon neden yeniden yapılmalı?
