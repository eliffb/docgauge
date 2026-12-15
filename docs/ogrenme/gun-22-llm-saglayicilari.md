# Gün 22: LLM sağlayıcıları

**Ne kurduk?** Dil modelleriyle konuşan katman. Aynı kod hem bilgisayardaki Ollama modeline hem Claude'a soru sorabiliyor. Hangi modelin kullanılacağı koddan değil, ayardan geliyor. Bugün henüz soru cevaplamıyoruz; Gün 23'te cevap bu katmanın üstüne kurulacak.

Kod: [base.py](../../backend/app/modules/providers/llm/base.py), [openai_compatible.py](../../backend/app/modules/providers/llm/openai_compatible.py), [anthropic.py](../../backend/app/modules/providers/llm/anthropic.py), [fake.py](../../backend/app/modules/providers/llm/fake.py), [config.py](../../backend/app/modules/providers/llm/config.py), [models.py](../../backend/app/api/v1/models.py). Testler: [test_llm_providers.py](../../backend/tests/unit/test_llm_providers.py). Karar: [ADR 12](../adr/0012-llm-providers.md).

## 1. Adapter ve Protocol

Her şirketin API'si farklı. Claude'da sistem talimatı ayrı bir alanda gider, OpenAI'da ilk mesaj olarak. Resimler farklı biçimde gönderilir, hatalar farklı kodlarla döner.

**Adapter** (uyarlayıcı), farklı bir API'yi bizim tek bir arayüzümüze çeviren sınıftır. Seyahat prizi gibi: duvardaki priz ülkeye göre değişir, cihazın fişi aynı kalır.

Arayüzü Python'da `Protocol` ile yazdık:

```python
class LLMProvider(Protocol):
    async def generate(self, request: GenerationRequest) -> GenerationResult: ...
    def stream(self, request: GenerationRequest) -> AsyncIterator[StreamEvent]: ...
    async def health_check(self) -> bool: ...
```

`Protocol` "bu üç metodu olan her sınıf bir LLMProvider'dır" der. Sınıfların ondan miras alması gerekmez; mypy metotların uyduğunu kontrol eder. Gün 16'daki `Embedder` de böyleydi.

Üç uygulama var:

| Adapter | Kimle konuşur | Nasıl |
|---|---|---|
| `openai_compatible` | OpenAI, Ollama, vLLM | `httpx2` ile doğrudan HTTP |
| `anthropic` | Claude | Anthropic'in resmi SDK'sı |
| `fake` | Hiç kimse | Testler için, para harcamaz |

**Neden yalnızca iki gerçek adapter?** Ollama ve vLLM, OpenAI'ın "Chat Completions" API'sini taklit eder. Tek adapter üçüne de yeter; aralarındaki fark yalnızca adres (`base_url`). Claude'un API'si ise gerçekten farklı. Arayüzün genel olup olmadığını asıl o sınıyor.

## 2. async ve streaming

**async:** Bir model cevabı saniyeler sürer. Bu sırada sunucu boş beklemesin, başka isteklere baksın diye fonksiyonlar `async def`. `await` "burada bekliyorum, bu arada başka işe bakabilirsin" demektir.

**Streaming:** Cevabı bitince tek parça almak yerine, model yazdıkça parça parça almak. ChatGPT'de cevabın kelime kelime belirmesi budur. İki faydası var:

1. Kullanıcı ilk kelimeyi hemen görür; 20 saniye boş ekrana bakmaz.
2. Uzun cevaplar zaman aşımına (timeout) uğramaz; bağlantıdan sürekli veri akar.

`stream()` bir **async generator**: `yield` ile her parçayı (`StreamEvent(delta="...")`) hemen dışarı verir. En son olayda bütün sonuç (`result`) vardır: tam metin, token sayıları, süreler. Testte "sonuç en son ve bir kez gelir" diye kontrol ediyoruz.

## 3. SSE (Server-Sent Events)

Streaming HTTP üzerinden nasıl gelir? **SSE** ile: sunucu bağlantıyı kapatmaz, her parçayı bir satır olarak yollar.

Ollama'dan kaydettiğimiz gerçek bir akış (kısaltılmış):

```
data: {"choices":[{"delta":{"content":"The capital"},"finish_reason":null}]}

data: {"choices":[{"delta":{"content":" of Turkey is Ankara."},"finish_reason":null}]}

data: {"choices":[{"delta":{"content":""},"finish_reason":"stop"}]}

data: {"choices":[],"usage":{"prompt_tokens":26,"completion_tokens":8}}

data: [DONE]
```

Claude'un akışı daha ayrıntılı: `message_start`, `content_block_delta`, `message_delta`, `message_stop` gibi olay türleri var. Bu farkı adapter saklıyor; geri kalan kod yalnızca `StreamEvent` görüyor.

Gün 24'te tarayıcıya giden chat cevabı da SSE olacak.

## 4. Sonuçta neler var?

| Alan | Ne | Neden lazım |
|---|---|---|
| `content` | Cevabın metni | |
| `served_model` | API'nin **gerçekte** çalıştırdığı model | İstenen adla çalışan model farklı olabilir. Benchmark'ta neyi ölçtüğümüzü bilmeliyiz |
| `finish_reason` | `stop`, `length`, `refusal`, `other` | `length`: cevap sınırda kesildi, eksik. `refusal`: güvenlik nedeniyle reddedildi |
| `input_tokens`, `output_tokens` | Token sayıları | Maliyet hesabı (M4) |
| `latency_ms` | Toplam süre | |
| `time_to_first_token_ms` | İlk kelimeye kadar geçen süre (TTFT) | Kullanıcının "sistem çalışıyor mu?" diye beklediği süre |

**Token:** Modelin metni böldüğü parçalar; kabaca bir kelimenin 3/4'ü. Hosted modellerde token başına ödenir. Gün 15'te chunk boyutunu da token ile ölçmüştük.

**finish_reason'ı neden normalize ettik?** Claude `end_turn` ve `max_tokens` der, OpenAI `stop` ve `length`. İkisini aynı dört değere çeviriyoruz. Yoksa "cevap kesildi mi?" sorusunu her sağlayıcı için ayrı ayrı sormak gerekirdi.

## 5. Hatalar ve tekrar deneme

Her sağlayıcının hataları dört ortak tipe çevriliyor:

| Hata | Örnek | Tekrar denemek işe yarar mı? |
|---|---|---|
| `RateLimitedError` | 429: çok sık istek | Evet, biraz bekleyince |
| `ProviderUnavailableError` | 503, 529 (aşırı yük), bağlantı yok | Evet |
| `ContextTooLongError` | Soru + belge parçaları modele sığmıyor | Hayır, aynı istek yine sığmaz |
| `InvalidRequestError` | Bilinmeyen model, yanlış ayar | Hayır |

**Tekrar denemeyi kim yapıyor?** Adapter'lar yapmıyor; SDK'nın kendi tekrar denemesini de kapattık (`max_retries=0`). Neden? İki katman birden tekrar denerse istek sayısı çarpılır: SDK 3 kez, üstündeki kod 3 kez = 9 istek. Karar tek yerde verilecek, hata yalnızca "denemeye değer mi" bilgisini (`retryable`) taşıyor.

## 6. Modeller ayardan: SSRF ve anahtarlar

Modeller `.env` içindeki tek bir JSON ayarından geliyor:

```
DOCGAUGE_LLM_MODELS=[{"id":"local","label":"Qwen, Ollama","provider":"openai_compatible","model":"qwen2.5:0.5b","base_url":"http://host.docker.internal:11434/v1"}]
```

**Neden kullanıcı adres veremiyor?** Kullanıcı `base_url` gönderebilseydi, sunucuya "şu adrese istek at" diyebilirdi; örneğin yalnızca sunucunun erişebildiği iç bir servise. Buna **SSRF** (Server-Side Request Forgery) denir. Adres yalnızca sunucu ayarından gelince bu yol kapanır.

**Anahtar nerede?** Ayarda anahtarın kendisi değil, onu tutan ortam değişkeninin **adı** var: `"api_key_env": "ANTHROPIC_API_KEY"`. Böylece anahtar ayar dosyasına, loglara, veritabanına ve API cevaplarına hiç girmez. Testte `/models` cevabında `api_key_env` geçmediğini de kontrol ediyoruz.

**Hosted model:** Claude seçilince belge parçaları Anthropic'in sunucusuna gider. `/models` bunu `hosted: true` diye bildiriyor; Gün 25'te arayüz kullanıcıya söyleyecek.

**Hatalı ayar başlangıçta durur.** Anthropic'in güncel SDK'sının kullandığı API sürümü `temperature` ayarını hiçbir modelde kabul etmiyor. Claude modeline temperature yazarsan sunucu açılmaz ve nedenini söyler. Her soruda tek tek hata almaktan iyidir.

**Temperature:** Modelin ne kadar "rastgele" seçim yapacağı. 0'a yakın: aynı soruya hep benzer cevap. Ollama'da kullanabiliyoruz, Claude'da kullanamıyoruz.

## 7. Sözleşme testleri ve kayıtlı cevaplar

**Sözleşme testi** (contract test): aynı testlerin her uygulamaya uygulanması. "Her sağlayıcı cevap metnini, modeli ve token sayılarını döner", "kesilen cevap `length` der", "429 her sağlayıcıda `RateLimitedError` olur" gibi. Yeni bir sağlayıcı eklenince bu testleri geçmesi gerekir.

**CI'da gerçek API çağrılmaz:** hem para harcar hem sonuç her seferinde değişir. Onun yerine **kayıtlı cevaplar** kullanıyoruz:

1. Ollama'ya gerçek istekler attık, cevapları dosyaya kaydettik ([tests/fixtures/llm](../../backend/tests/fixtures/llm/)).
2. Testte sahte bir HTTP katmanı (`Replay`) her isteğe bu kayıtla cevap veriyor. Adapter gerçek bir sunucuyla konuştuğunu sanıyor.
3. Aynı katman gönderilen isteği de saklıyor. Böylece "sistem talimatı Claude'da ayrı alana, OpenAI'da ilk mesaja gitti mi?" diye kontrol edebiliyoruz.

Dürüst not: Claude'un kayıtları gerçek değil, belgelenen biçime göre elle yazıldı, çünkü API anahtarı yok. Anahtar olunca gerçek kayıtlarla değiştirilmeli. Bunu fixture klasöründeki README de söylüyor.

**Testleri bilerek bozduk.** Adapter'da `max_tokens → length` eşlemesini ve 5xx kontrolünü geçici olarak bozunca iki test kırıldı. Hiç kırılmayan bir test hiçbir şeyi kontrol etmiyor olabilir; Gün 6'daki mutation testing fikri buydu.

## 8. Bugün bulunan iki CI hatası

Gün 21'i gönderince CI kırmızı oldu. İki ayrı hata çıktı:

**1. Yarış durumu (race condition):** Belge sayfası, işi (job) iki ayrı sorguyla okuyordu. İkisinin arasında worker işi aldı. SQLAlchemy ikinci sorguda satırı buldu ama bellekteki eski kopyayı yenilemedi (**identity map**: aynı satır bir oturumda tek nesnedir, varsayılan olarak üzerine yazılmaz). Eski kopyada `stage` boştu, cevap 500 oldu. Çözüm: o sorguya `populate_existing=True`, yani "bulduğun satırla nesneyi güncelle". Hatayı yeniden üreten bir test yazdık; düzeltmeden önce kırıldı, sonra geçti.

**2. İçe aktarma (import) yan etkisi:** `app.cli` yüklenirken Celery'yi de yüklüyordu, Celery de ayarları okuyordu. CI'daki testlerin ayarı yoktu. Bizim makinede `.env` dosyası olduğu için hata görünmüyordu: "bende çalışıyor" hatasının klasik örneği. Çözüm: Celery'yi yalnızca onu kullanan komutun içinde yüklemek. Testi de ayarsız, boş bir klasörde çalışıyor.

## Kendin dene

Ollama'daki küçük modeli ayarla. `.env` dosyasına ekle (tek satır):

```
DOCGAUGE_LLM_MODELS=[{"id":"local","label":"Qwen 2.5 0.5B, Ollama","provider":"openai_compatible","model":"qwen2.5:0.5b","base_url":"http://host.docker.internal:11434/v1"}]
```

Sonra:

```powershell
docker compose up --build -d api
```

API belgelerinde (http://127.0.0.1:8000/docs) giriş yap, sonra:

1. `GET /models`: modelin listede mi? `hosted` ne diyor?
2. `POST /models/local/health`: `available: true` mu? Ollama'yı kapatıp tekrar dene.
3. `.env`'de `model` adını `qwen3:4b` yap (bu model sende yok), API'yi yeniden başlat ve health'e bak.
4. Bir Claude modeli ekle ve içine `"temperature": 0.2` yaz. API açılıyor mu? `docker compose logs api` ne diyor?

## Sorular

1. Adapter nedir? Ollama ve vLLM için neden ayrı adapter yazmadık?
2. `Protocol` ile miras almak (inheritance) arasındaki fark ne?
3. Streaming kullanıcıya ne kazandırır? TTFT neyi ölçer?
4. `served_model` neden istenen model adıyla aynı olmayabilir? Benchmark için neden önemli?
5. Hangi hatalarda tekrar denemek işe yarar, hangilerinde yaramaz? Neden tek katman tekrar denemeli?
6. SSRF nedir? Modellerin adresini kullanıcıdan almamak bunu nasıl önler?
7. Ayarda neden anahtarın kendisini değil, ortam değişkeninin adını tutuyoruz?
8. Sözleşme testi nedir? Kayıtlı cevaplarla test etmenin faydası ve sınırı ne?
9. SQLAlchemy'nin identity map'i bugünkü hataya nasıl yol açtı?
