# Gün 30: Deney runner'ı

Bir deney, aynı sorular üzerinde ölçülen birkaç ayardan oluşur. Bugün deneyleri bir dosyadan
çalıştırıyoruz. Deney yarıda kalırsa kaldığı yerden devam ediyor ve her sonuç, nasıl üretildiğini
anlatan bilgilerle birlikte saklanıyor.

## 1. Deney dosyası (YAML)

```yaml
name: prompts
dataset: ../../datasets/mini   # dosyaya göre göreli yol
runs:
  - model: llama3-8b
    prompt: answer-v1
    rerank: false
  - model: llama3-8b
    prompt: answer-v2
    rerank: false
```

- **Bildirimsel (declarative) tanım:** Komut satırında uzun bir seçenek listesi yazmak yerine,
  deney bir dosyada tanımlanıyor. Dosya git'te durduğu için deneyin tam olarak ne olduğu da
  kayıt altında kalıyor.
- **`extra="forbid"`:** `temprature` gibi yanlış yazılmış bir alan sessizce yok sayılmaz, hata
  verir. Yok sayılsaydı deney, sen fark etmeden varsayılan ayarla çalışırdı.
- **`yaml.safe_load`:** Düz `yaml.load`, YAML içindeki etiketlerle Python nesnesi
  oluşturabilir. Bu da dosyadan kod çalıştırılabilmesi demek. `safe_load` yalnızca liste,
  sözlük, metin ve sayı okur.

Kod: [experiment.py](../../backend/app/modules/evaluation/experiment.py)

## 2. JSONL ve kaldığı yerden devam (resume)

Her ayarın (run) cevapları `experiments/runs/<deney>/<ayar>.jsonl` dosyasına yazılıyor.
**JSONL** formatında her satır ayrı bir JSON nesnesidir. Her cevap gelir gelmez bir satır
ekleniyor ve dosya hemen diske yazılıyor (`flush`).

- Deney durursa (laptop uykuya geçer, model sunucusu çöker, Ctrl+C), aynı komut yeniden
  çalıştırılır. Satırı olan sorular atlanır.
- Çökme sırasında yarım kalan son satır okunamaz. O soru yeniden sorulur.
- Bu yaklaşımın adı **checkpoint**: iş küçük parçalara bölünür ve her parça bitince kaydedilir.

Tek bir büyük JSON dosyası bu işe uygun olmazdı, çünkü dosya ancak her şey bitince tamamlanır.

## 3. Hangi koşulda devam edilebilir?

Aynı ayarın sonuçları iki farklı kurulumun karışımı olmamalı. `<ayar>.meta.json` dosyası şunları
saklıyor:

| Alan | Neden |
|---|---|
| Veri seti hash'i | Sorular değiştiyse sonuçlar karşılaştırılamaz |
| Prompt hash'i | Aynı sürüm adıyla farklı bir metin kullanılmış olabilir |
| Model ve **Ollama digest'i** | `llama3:8b` adı yarın başka ağırlıkları gösterebilir; digest dosyaların parmak izidir |
| Pipeline hash'i, embedding modeli | Arama değişirse kaynaklar değişir |
| Git SHA'ları | Kod değişebilir; her oturumun commit'i listeye eklenir |

Bunlardan biri değiştiyse runner devam etmiyor. Ya deneye yeni bir ad verilir ya da o ayarın
dosyaları silinip baştan başlanır.

## 4. Hatalar gizlenmez

Zaman aşımı ya da API hatası, cevap gibi kaydediliyor (`"error": "TimeoutError: ..."`) ve
**yanlış** sayılıyor:

- Hataları sonuçtan çıkarmak, sık hata veren bir ayarı olduğundan iyi gösterir. Buna
  **survivorship bias** (hayatta kalan yanılgısı) denir: yalnızca ayakta kalanlara bakıp karar
  vermek.
- Cevapsız bir soruda hata, doğru "belgelerde yok" sayılmıyor.
- Hata oranı tabloda ayrı bir sütun olarak gösteriliyor.
- Art arda 3 hata gelirse model sunucusu çökmüş demektir ve runner duruyor. Sorun düzelince
  `--retry-errors` ile hatalı sorular yeniden soruluyor.

## 5. Yeniden üretilebilirlik (reproducibility)

Hosted bir model aynı girdiye farklı cevap verebilir. Bu yüzden tekrar üretilebilen şey cevap
değil, **konfigürasyondur**: aynı veri, aynı prompt, aynı model ve aynı kod. Ham çıktılar da
saklandığı için yeni bir metrik eski koşulara modeli yeniden çağırmadan uygulanabiliyor. Gün
29'daki yeniden puanlama bunun bir örneğiydi.

## Kendin dene

```powershell
cd backend
.venv/Scripts/python -m pytest tests/unit/test_experiment.py -v
# Yığın ve Ollama açıkken:
.venv/Scripts/python -m app.cli dataset experiment ../experiments/configs/prompts.yaml --owner <hesabın>
# Yarıda Ctrl+C yap, aynı komutu tekrar çalıştır: "N done, M to go" yazmalı.
.venv/Scripts/python -m app.cli dataset compare ../datasets/mini ../experiments/runs/prompts/llama3-8b-answer-v1-s5-norerank.jsonl ../experiments/runs/prompts/llama3-8b-answer-v2-s5-norerank.jsonl
```

## Sorular

1. Neden tek bir JSON dosyası yerine JSONL kullanıyoruz?
2. Çökme sırasında yarım kalan bir satıra ne oluyor?
3. Git SHA değişince deney devam ediyor, ama prompt hash'i değişince durduruluyor. Neden?
4. Ollama digest'i neyi korur? Yalnızca model adını kaydetmek neden yetmez?
5. Hataları sonuçtan çıkarmak hangi yanılgıya yol açar?
6. Art arda 3 hatada runner neden duruyor?
7. `yaml.load` ile `yaml.safe_load` arasındaki fark nedir?
