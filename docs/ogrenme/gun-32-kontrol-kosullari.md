# Gün 32: Kontrol koşulları (closed-book ve oracle)

Gün 29'da Llama 3 8B, answer-v1 ile soruların %78'ini doğru cevapladı. Bu sayı iki şeyi
söylemiyor: kalan %22 neden yanlış, ve doğru olan %78 gerçekten belgelerden mi geliyor? Bugün
bu iki soruyu cevaplayan iki **kontrol koşulu** ekledik.

## 1. Kontrol koşulu nedir?

Deney biliminden gelen bir fikir: Sonucu etkileyen bir parçayı bilerek "mükemmel" ya da
"yok" yapıp ne değiştiğine bakarsın. İlaç denemesindeki plasebo grubu gibi.

| Koşul | Modele verilen | Cevapladığı soru |
|---|---|---|
| `retrieval` | Aramanın bulduğu kaynaklar (normal ayar) | Sistem ne kadar iyi? |
| `oracle` | Cevabın olduğu sayfalar, bütün hâliyle | Arama mükemmel olsaydı model ne yapardı? |
| `closed_book` | Hiçbir şey | Model cevabı ezbere biliyor mu? |

"Oracle", her şeyi bilen kâhin demek. Burada kâhin, doğru sayfaları bilen bir arama.

Kod: [experiment.py](../../backend/app/modules/evaluation/experiment.py) (`context` alanı),
[answers.py](../../backend/app/modules/evaluation/answers.py) (`answer_question`)

## 2. Oracle: hata aramada mı, modelde mi?

Oracle'da arama yapılmıyor. Veri setindeki kanıt sayfaları (`evidence`) veritabanından
okunuyor ve kaynak olarak veriliyor
([service.py](../../backend/app/modules/answering/service.py), `page_sources`). Sonra iki
koşu soru soru karşılaştırılıyor (`dataset attribute`):

| Normal | Oracle | Sayfa kaynaklarda mıydı? | Sonuç |
|---|---|---|---|
| doğru | - | - | doğru |
| yanlış | doğru | hayır | **arama kaçırdı** |
| yanlış | doğru | evet | **arama gürültüsü**: sayfa oradaydı ama diğer kaynaklar modeli şaşırttı |
| yanlış | yanlış | - | **model**: doğru sayfalarla da yanlış |

Bu tür bir analize **hata atfı (error attribution)** veya **ablation** denir. Bir sistemi
parçalarına ayırıp her parçanın katkısını ölçmek.

**Bir tuzak:** Oracle bütün sayfayı veriyor, normal ayar ise chunk'ları. Bütün sayfa daha fazla
bağlam demek. Bu yüzden oracle, mükemmel bir chunk aramasından bile biraz daha iyi sonuç
verebilir. Oracle'ı bir **üst sınır** olarak oku, kesin bir hedef olarak değil.

**Cevapsız sorular:** Bunların kanıt sayfası yok. Oracle bu sorular için normal arama yapıyor,
böylece "belgelerde yok" demek iki koşulda da aynı şekilde ölçülüyor.

## 3. Closed-book: veri sızıntısı (contamination)

Büyük dil modelleri internetin büyük bir kısmıyla eğitildi. KVKK gibi bir kanun büyük
ihtimalle eğitim verisindeydi. Model bir soruyu belgeye bakmadan cevaplayabiliyorsa, o soru
"belgeyi okuyabiliyor mu?" sorusunu değil, "bunu ezberlemiş mi?" sorusunu ölçüyor. Buna
**benchmark contamination** (veri sızıntısı) denir.

- Closed-book'un kendi prompt'u var:
  [closed-book-v1.txt](../../backend/app/modules/answering/prompts/closed-book-v1.txt).
  Kaynak yok, alıntı yok. Bilmiyorsa `NOT_FOUND` yazacak.
- Burada yalnızca **Correct** anlamlı. Kaynak olmadığı için Grounded her zaman 0.
- Closed-book skoru yüksek çıkarsa o sorular değiştirilmeli ya da ayrı raporlanmalı.

## 4. Eski deneyler bozulmasın: geriye uyumluluk

`RunConfig`'e yeni bir alan eklemek, eski koşuların meta bilgisini "değişti" gösterirdi ve
Gün 30'daki kaldığı yerden devam kuralı bu koşuları durdururdu. Bunu önlemek için
`fingerprint()` varsayılan değeri (`retrieval`) meta'ya yazmıyor, run anahtarı da aynı kalıyor.
Yeni bir alan, varsayılan değeriyle eskisiyle aynı anlamı taşımalı. **Geriye uyumluluk
(backward compatibility)** budur.

## 5. Yayımlanmış prompt değişmez

Yeni prompt yeni bir dosya. Testteki `PUBLISHED` listesine hash'iyle eklendi. Dosyada tek bir
karakter değişirse test kırılıyor. Saklanan her cevap, hangi metinle üretildiğini hash'iyle
kanıtlıyor.

## Kendin dene

```powershell
cd backend
.venv/Scripts/python -m pytest tests/unit/test_controls.py -v
# Ollama açıkken, üç koşu:
.venv/Scripts/python -m app.cli dataset experiment ../experiments/configs/controls.yaml --owner <hesabın>
.venv/Scripts/python -m app.cli dataset attribute ../datasets/mini ../experiments/runs/controls/llama3-8b-answer-v1-s5-norerank.jsonl ../experiments/runs/controls/llama3-8b-answer-v1-oracle.jsonl --closed-book ../experiments/runs/controls/llama3-8b-closed-book-v1-closedbook.jsonl
```

## Sorular

1. Normal ayarda yanlış, oracle'da doğru olan bir soru neyi gösterir?
2. "Arama kaçırdı" ile "arama gürültüsü" arasındaki fark nedir? Hangisini reranker düzeltebilir?
3. Oracle neden sistemin değil, aramanın üst sınırıdır? Bütün sayfa vermenin etkisi nedir?
4. Closed-book'ta yüksek bir Correct skoru neden kötü haberdir?
5. Cevapsız sorular oracle'da neden normal arama ile soruluyor?
6. `fingerprint()` varsayılan `context` değerini neden meta'ya yazmıyor?
