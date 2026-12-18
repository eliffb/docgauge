# Gün 26: Cevap kalitesini ölçmek

Gün 23'te Llama 3 8B'nin cevapları zayıf görünmüştü: alıntı olarak tablo başlıkları, kaynakta olmayan alıntılar. Bir sürü iyileştirme fikrimiz vardı. Bugün bunları **tahminle değil ölçerek** seçtik. Kararlar: [ADR 16](../adr/0016-answer-settings.md). Bütün sonuçlar: [experiments/results/answers.md](../../experiments/results/answers.md).

## 1. Arama ile modeli ayrı ölçmek

Bir cevap iki yerde bozulabilir:

1. **Arama** doğru sayfayı bulamamıştır: model ne kadar iyi olursa olsun cevabı göremez.
2. Arama bulmuştur ama **model** onu kullanamamıştır.

İkisini karıştırırsak yanlış şeyi düzeltiriz. `dataset answer` her soru için ikisini ayrı yazıyor:

- **Retrieved:** cevabın sayfası modele verilen kaynaklar arasında mı? (arama)
- **Grounded:** cevap o sayfayı, kaynakta gerçekten bulunan bir alıntıyla gösteriyor mu? (model)
- **Grounded if retrieved:** yalnızca aramanın bulduğu sorularda grounded oranı. Saf model başarısı.
- **Abstained:** cevabı belgelerde olmayan 8 soruda "belgelerde yok" demek. Buna **çekimserlik** (abstention) denir. Uydurmak yerine çekimser kalmak, kanıta dayalı bir sistemde iyi davranıştır.

Sonuç: arama 32 sorunun 31'inde doğru sayfayı buluyor (%97). Kayıpların neredeyse tamamı modelde.

**Grounded, doğruluk değildir.** Model doğru sayfayı doğru alıntıyla gösterip yine de yanlış bir şey söyleyebilir. Cevabın anlamca doğru olup olmadığını ölçmek bir **hakem** (judge) ister; o M4'te geliyor. O zamana kadar raporlarda her cevap okunmak üzere duruyor.

## 2. Sonuçlar

`mini` setinin 40 sorusu, reranker kapalı, sıcaklık (temperature) 0:

| Model | Prompt | Kaynak | Düzeltme | Grounded | Çekimser | Doğrulanan alıntı | Ortanca s |
|---|---|---:|---|---:|---:|---:|---:|
| Llama 3 8B | answer-v1 | 5 | yok | 47 | 100 | 64 | 4,8 |
| Llama 3 8B | answer-v2 | 5 | yok | **59** | 100 | 71 | 4,9 |
| Llama 3 8B | answer-v2 | 8 | yok | 59 | 100 | 69 | 4,7 |
| Llama 3 8B | answer-v2 | 5 | var | 62 | 100 | 83 | 5,8 |
| Qwen2.5 7B | answer-v2 | 5 | yok | 56 | 88 | 74 | 4,7 |
| Qwen2.5-VL 3B | answer-v2 | 5 | yok | 9 | 0 | 12 | 1,9 |

Sıcaklık 0 olduğu için model her seferinde aynı cevabı verir (**belirlenimci**, deterministic). Böylece iki ayar arasındaki fark ayardan gelir, şanstan değil.

## 3. Prompt sürümleri: answer-v2

v1'de alıntı kuralı belirsizdi. v2'de:

- Cevap ilk cümlede.
- Alıntı en az altı kelimelik **tam bir cümle**; başlık, tablo başlığı asla.
- Alıntılar yalnızca `---` çizgisinin altında.
- Bir **örnek** (few-shot): modele biçimi göstermek, anlatmaktan daha iyi çalışır.

Örnek **uydurma bir belgeden**. İlk taslakta örnek soru "Kurul kaç üyeden oluşur?" idi, veri setinde aynı soru vardı! Bu, ölçümü bozardı: model cevabı prompt'tan kopyalardı. Buna **veri sızıntısı** (data leakage) denir. Prompt'a, değerlendirme setinden hiçbir şey girmemeli.

Prompt dosyaları değişmez: v1 olduğu gibi duruyor, v2 yeni bir dosya. Bir test, yayımlanmış prompt'ların SHA-256 özetinin değişmediğini kontrol ediyor. Böylece eski bir cevabın hangi metinle üretildiği her zaman bilinir.

## 4. Yanlış etiket: alıntı doğru, numara yanlış

Qwen'in ilk sonucu %34 çıktı. Raporu okuyunca şunu gördük: kvkk-01'in alıntısı 5. sayfada harfi harfine vardı ama "doğrulanmadı" sayılmıştı. Sebep: cümle S1'deydi, model S2 yazmıştı. Komşu kaynakların numaralarını karıştırıyordu.

Alıntı yine de bir şey kanıtlıyor: verilen kaynaklardan **birinde** gerçekten var. Artık kontrol, alıntıyı önce modelin yazdığı kaynakta, bulamazsa modele verilen diğer kaynaklarda arıyor. Bulursa alıntıyı o kaynağa bağlıyor (`found_in`). Ekranda "Quote found, in S1: the model named the wrong part" yazıyor ve tıklayınca doğru sayfa açılıyor. Qwen %56'ya çıktı.

Ders: **ölçüm aracının kendisi de hata yapabilir.** Bir sonuç beklenmedik görünüyorsa, önce raporu aç ve tek tek örneklere bak.

## 5. Zayıf kanıt

"LLM Tool'lar Amaç" bir tablo başlığı: kaynakta gerçekten var ama hiçbir şeyi kanıtlamıyor. Bunları ayırıyoruz:

- 5 kelimeden kısa **ve** cümle gibi bitmeyen (nokta, soru işareti yok) alıntılar,
- tamamı büyük harfle yazılmış alıntılar (başlıklar)

**zayıf** (weak) sayılıyor. Doğrulanmış kalıyorlar ama ekranda "only a few words: weak evidence" yazıyor. İlk kural yalnızca kelime sayısına bakıyordu ve "Kurul, dokuz üyeden oluşur." gibi tam bir cümleyi de zayıf sayıyordu; testi ekleyip kuralı düzelttik.

## 6. Context window ve 8 kaynak

Ollama'nın varsayılan **context window**'u 4096 token ve fazlasını **hata vermeden baştan kesiyor**: ilk giden sistem prompt'u, yani kurallar. 8 kaynak + 1024 token cevap bu sınıra sığmıyor. Artık model ayarındaki `context_tokens` ile prompt önceden tahmin ediliyor ve sığmayan kaynaklar sondan atılıyor. "8 kaynak" ölçümünde soruların çoğunda aslında 6 kaynak gitti; en büyük prompt 3090 token oldu.

Sonuç: 8 kaynak, 5'ten iyi değil. Daha fazla bağlam her zaman daha iyi cevap demek değil; küçük modeller çok kaynakta dikkatini dağıtabiliyor.

## 7. Düzeltme isteği ve gürültü

Doğrulanamayan bir alıntıda modele bir kez daha soruyoruz: "Bu kaynakların alıntısı bulunamadı, tam cümleyi kopyala." Sonuç: grounded %59'dan %62'ye çıktı, süre bir saniye uzadı.

%3, 32 sorudan **bir soru** demek. Bu kadar küçük bir sette bir soruluk fark **gürültü** (noise) olabilir: başka bir soru seti farklı sonuç verebilirdi. Kural: tek soruya bakarak ayar yapılmaz. Düzeltme isteği bir seçenek olarak kaldı (`--repair`), chat'te kapalı. Daha büyük sette (M4) tekrar ölçülecek.

## 8. Model seçimi

Qwen2.5 7B, Llama'ya çok yakın (%56 ve %59) ama cevabı belgede olmayan bir soruya kendi bilgisinden cevap verdi. Kanıta dayalı bir sistemde bu daha ağır bir hata: kullanıcı belgede olmayan bir şeyi belgede varmış gibi okur. Llama 3 8B varsayılan kaldı.

Qwen2.5-VL 3B (resim okuyabilen küçük model) metinde çok zayıf: %9. 3 milyar parametre bu iş için az. Resimli modu ölçmek için daha güçlü bir model ya da GPU gerekiyor (Gün 27).

## 9. Bir altyapı hatası

İlk resimli ölçüm `No module named 'PIL'` ile çöktü. JPEG kodlayan Pillow, yerelde başka bir paketin bağımlılığı olarak kuruluydu, Docker imajında ise yoktu. Testler yerelde geçiyordu. Buna **örtük bağımlılık** (transitive dependency) sorunu denir: kodun doğrudan kullandığı her paket doğrudan bağımlılık olarak yazılmalı. Pillow artık `pyproject.toml`'da.

## Kendin dene

```powershell
docker compose run --rm -v ./datasets:/datasets -v ./experiments:/experiments api python -m app.cli dataset answer /datasets/mini --owner dev@docgauge.local --model local --no-rerank --limit 5
```

1. Raporu aç (`experiments/results/` altında, `--limit` ile tabloya eklenmez). Hangi sorularda "Grounded: no"? Cevabı ve alıntıyı oku: arama mı, model mi kaybetti?
2. `--prompt answer-v1` ile aynı 5 soruyu dene. Fark görüyor musun? 5 soru karar vermek için yeterli mi?
3. `--sources 8` ile çalıştırıp loglarda `sources_left_out_for_context` uyarısını ara.

## Sorular

1. Arama ve modeli neden ayrı ölçüyoruz? "Grounded if retrieved" neyi gösterir?
2. Grounded bir cevap neden yine de yanlış olabilir? Bunu nasıl ölçeceğiz?
3. Prompt örneğinde veri setinden bir soru kullanmak neden ölçümü bozar?
4. Qwen'in ilk sonucu neden olduğundan kötü göründü? Bunu nasıl fark ettik?
5. Ollama uzun bir prompt'u nasıl kısaltıyor, bu neden tehlikeli?
6. Düzeltme isteğini neden chat'te açmadık?
7. Neden Qwen2.5 7B yerine Llama 3 8B'yi seçtik, oysa doğrulanan alıntı oranı Qwen'de daha yüksek?
8. Örtük bağımlılık nedir? Testler neden bu hatayı yakalamadı?
