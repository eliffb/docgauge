# Gün 29: Cevap doğruluğu ve güven aralığı

Bugüne kadar cevabın **nereden** geldiğini ölçtük (grounded). Bugün cevabın **doğru** olup
olmadığını ölçüyoruz ve iki ayardan hangisinin daha iyi olduğunu **şansa karşı** sınıyoruz.

## 1. Cevap anahtarı (answer key)

Doğru cevabı kelimesi kelimesine beklemek işe yaramaz: "En geç otuz gün" ile "30 gün içinde"
aynı cevaptır. Bunun yerine her soruya cevabın olmazsa olmaz parçalarını yazdık:

```json
"answer": "En geç otuz gün içinde, kural olarak ücretsiz.",
"answer_keys": ["30"]
```

- `|` alternatif demek: `"onar|repair"`.
- Anahtar bir **kök** (stem): `onar`, "onarım", "onarılması" ve "onarımı" kelimelerinin hepsiyle
  eşleşir. Türkçe eklemeli (agglutinative) bir dil olduğu için tam kelime eşleştirmesi tutmaz.
- Veri seti yüklenirken beklenen cevabın kendi anahtarlarını içerip içermediği kontrol edilir.
  İçermiyorsa anahtar yanlış yazılmıştır.

Kod: [correctness.py](../../backend/app/modules/evaluation/correctness.py)

## 2. Türkçe normalizasyon

| Sorun | Örnek | Çözüm |
|---|---|---|
| `"I".lower()` → `i` | IĞDIR → iğdir (yanlış) | Türkçede önce I→ı, İ→i |
| `"İ".lower()` → `i̇` | i + birleşen nokta (U+0307) | Aynı dönüşüm |
| Şapka ve noktalı harfler | zekâ / zeka, müdürü / muduru | NFKD ile ayır, işaretleri at |
| Sayı biçimi | Türkçede 15.000 = on beş bin, İngilizcede 15.000 = on beş | Ayracı dile göre oku |
| Yazıyla sayı | otuz, on dört, yüz doksan beş, thirty-six | Kelimeleri sayıya çevir |
| Ekli sayı | "yüzde birini", "ikisi" | Bilinen ekleri sayıdan ayır |
| Sayıya benzeyen kelime | "yüzde", "ona", "onu" | İstisna listesi |

**Unicode normalizasyon formları:** NFC harfi tek kod noktası olarak saklar (ş). NFKD ise harfi
ve işaretini ayırır (s + ¸). İşaretleri atınca "ş" "s" olur.

## 3. Correct ve Supported

- **Correct:** cevapta bütün anahtarlar var.
- **Supported:** cevap hem doğru hem grounded. DocGauge'un asıl hedefi bu: doğru cevap ve onu
  gösteren gerçek bir alıntı.

İkisi ayrı ölçülmeli. Örneğin Qwen2.5-VL 3B cevapların %66'sında doğru, ama ancak %9'unda
kanıtlı. Cevap doğru olsa bile kullanıcı ona güvenemez.

## 4. Bootstrap güven aralığı

40 soruluk bir sette tek bir soru 2,5 puan eder. "%59" sonucunun ne kadar kesin olduğunu bilmek
gerekir. **Bootstrap** yöntemi şöyle çalışır:

1. Sorulardan, aynı soru birden fazla kez seçilebilecek şekilde (yerine koyarak), yine 32 soru seç.
2. Oranı hesapla.
3. Bunu 10.000 kez tekrarla ve sonuçların ortadaki %95'ini al.

Sonuç `59 (41-75)` gibi görünür. Aralık geniş, çünkü set küçük. Seed sabit tutulduğu için aynı
rapor her seferinde aynı aralığı verir.

Kod: [stats.py](../../backend/app/modules/evaluation/stats.py)

## 5. Paired bootstrap: hangi ayar daha iyi?

İki ayar **aynı sorularda** ölçüldü. Bu yüzden fark her soru için ayrı hesaplanır (+1, 0 veya −1)
ve güven aralığı bu farkların ortalamasından çıkarılır. Kolay ve zor soruların yarattığı
dalgalanma böylece iki tarafta birbirini götürür. Aralık sıfırı içeriyorsa sonuç "karar yok"
olur.

```
dataset compare ../datasets/mini v1.json v2.json
correct  78% -> 66%  difference -12 points (-25 to -3), better on 0, worse on 4 of 32: first is better
```

## 6. Bugünün dersi: metrik seçimi kararı değiştirir

Gün 26'da answer-v2'yi grounded metriğine bakarak seçmiştik (+12 puan). Bugün aynı ham cevapları
yeniden puanladık:

- v2'nin grounded üstünlüğü **istatistiksel olarak kesin değil**.
- v2'nin doğrulukta kaybı ise **kesin**: v2 bazen soruya cevap vermek yerine kaynaktan komşu bir
  cümleyi aynen kopyalıyor.

Bu yüzden **ham çıktı saklanır**: modele yeniden sormadan yeni bir metrikle eski koşular
puanlanabiliyor. Ayrıntılar [ADR 17](../adr/0017-answer-correctness.md)'de.

## 7. Sınırlar

- Anahtar yalnızca cevapta **ne olması gerektiğini** söyler. Doğru sayının yanında yanlış bir sayı
  da olan cevap yine geçer. Bu durumu yakalamak judge'ın işi (Gün 33).
- Ünsüz yumuşaması desteklenmiyor: "dört" → "dördü" sayı olarak okunmaz.

## Kendin dene

```powershell
cd backend
.venv/Scripts/python -m app.cli dataset score ../datasets/mini ../experiments/results/mini-v1-answers-llama3-8b-answer-v2-s5-norerank-20261215-163635.json
.venv/Scripts/python -c "from app.modules.evaluation.correctness import tokens; print(tokens('Bin dokuz yüz seksen yedi yılında %2,5', 'tr'))"
```

## Sorular

1. Python'da `"İSTANBUL".lower()` neden Türkçe için yanlış sonuç verir? Kodda bunu nasıl düzelttik?
2. "15.000" Türkçe bir cevapta ne demek, İngilizce bir cevapta ne demek?
3. Anahtarlar neden tam kelime değil de kök olarak yazılıyor?
4. Correct ile Supported arasındaki fark nedir? Qwen2.5-VL örneği neyi gösteriyor?
5. Bootstrap'te seed neden sabit tutuluyor?
6. İki ayarı karşılaştırırken neden paired bootstrap kullanıyoruz?
7. v1'den v2'ye grounded +12 puan arttı ama "karar yok" dendi. Neden?
8. Anahtar yöntemi hangi yanlış cevabı yakalayamaz?
