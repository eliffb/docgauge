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

## 7. judge-v2: dil de notun parçası

Türkçe soruya İngilizce cevap, içeriği doğru olsa bile bir Türk okuyucu için tam cevap değil.
`judge-v1` yalnızca içeriği karşılaştırıyor ("dil puanlanmaz" diyor). Bu kural etiketlerde
var ama judge'da yoksa, kappa judge'ın kötü olduğu için değil, iki tarafın farklı kurallarla
puanladığı için düşer. Önce kuralı ikisinde de aynı yapmak gerekiyor.

`judge-v2` iki şey ekliyor:

- Prompt'a sorunun dili açıkça yazılıyor: `Question (Turkish): ...`. Dil, veri setindeki
  `language` alanından geliyor. Küçük bir modelin dili tahmin etmesine güvenmek yerine ona
  söylemek daha sağlam.
- Kural: cevabın kendi cümleleri başka dildeyse karar **en fazla `partial`**. Belgeden alıntılar,
  tek tük yabancı kelimeler ("et owners") ve yalnızca sayı ya da isimden oluşan cevaplar ("GV.SC",
  "Six") sayılmıyor.

`judge-v1` silinmedi ve değişmedi: yayımlanmış prompt'lar asla değişmez, değişiklik yeni bir
dosyadır. İkisi aynı etiket dosyasında çalıştırılınca aradaki fark, dil kuralının kendisini
gösteriyor. Kararlar `<dosya>.judge-v1-<model>.jsonl` ve `<dosya>.judge-v2-<model>.jsonl`
olarak ayrı yazılıyor.

### Ölçüm ne dedi?

Judge olarak Qwen 2.5 7B kullanıldı ve 50 cevap puanlandı. "Doğru mu, değil mi" kappa'sı
`judge-v1` için 0,43, `judge-v2` için 0,31. İkisi de 0,6 eşiğinin altında. Beklentinin tersine
`judge-v2` daha kötü çıktı:

- İngilizce cevaplara yine "correct" dedi, hatta gerekçesine "dil de uyuyor" yazdı. Kural
  prompt'ta vardı ama model uygulamadı.
- Ek kural modeli genel olarak sertleştirdi. "Kelime sırası farklı", "para birimi yok" gibi
  gerekçelerle doğru Türkçe cevapları `partial`'a düşürdü.

Dersi: **Küçük bir modele kural eklemek, o kuralı uyguladığı anlamına gelmez.** Prompt uzayınca
model başka yerlerde de davranış değiştirebilir. Dil gibi mekanik bir kontrolü kodla yapmak daha
güvenilir. Modelin işi yalnızca içeriği karşılaştırmak olmalı. Bu yüzden her prompt değişikliği
yeniden kalibre ediliyor: sonuç tahmin edilemiyor, ancak ölçülebiliyor. Varsayılan judge,
daha iyi ölçülen `judge-v1` olarak kaldı.

### 8. Dil kontrolü kodda

[language.py](../../backend/app/modules/evaluation/language.py) cevabın dilini model kullanmadan
buluyor:

1. Kaynak işaretleri (`[S1]`, `[Source]`) ve tırnak içindeki alıntılar çıkarılıyor. Bunlar
   cevabın kendi cümleleri değil.
2. Üçten az kelime kalırsa ("Six", "GV.SC", "8 40") cevabın bir dili yok sayılıyor.
3. Görev kelimeleri sayılıyor: İngilizce için "the, is, of", Türkçe için "ve, bir, için".
   Türkçe harfler (ı, ğ, ş) daha az ağırlık alıyor, çünkü İngilizce bir cümlede "Kişisel
   Verileri Koruma Kurulu" gibi Türkçe bir isim geçebilir.

Model içeriği puanlıyor; içerik doğru ama dil yanlışsa kod kararı `partial`'a indiriyor.
Bunun sonucunda kappa 0,43'ten 0,70'e çıktı. Yine de aralığın alt ucu (0,48) 0,6'nın altında,
yani judge hâlâ ana metrik değil.

İki dürüstlük notu:

- **Geliştirme verisi:** Kural bu 50 cevaba bakarak yazıldı. Aynı veriyle ölçülen sonuç
  iyimserdir. Gerçek test, yeni cevaplardan oluşan bir etiket dosyası.
- **Tekrarlanabilirlik:** Sıcaklık 0 olmasına rağmen aynı judge iki çalıştırmada 50 karardan
  2'sini değiştirdi. GPU üzerinde hesaplar her seferinde bit bit aynı olmayabiliyor. Bu yüzden
  judge'ın kararları dosyada saklanıyor ve yeniden üretmek yerine o dosya kullanılıyor.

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
8. Etiketler dil kuralını içerip judge içermezse kappa'ya ne olur? Bu judge'ın hatası mı?
9. Sorunun dili neden judge'a tahmin ettirilmiyor da açıkça veriliyor?
10. Kural aynı veriye bakarak yazıldıysa ölçülen kappa neden iyimserdir?
11. Sıcaklık 0 iken kararlar neden yine de değişebilir?
