# Gün 24: Chat API

**Ne kurduk?** Gün 23'teki cevap akışını API'ye taşıdık. Tarayıcı bir soru gönderiyor; sunucu önce bulduğu kaynakları, sonra cevabı model yazdıkça parça parça, en sonda da doğrulanmış kaynakları gönderiyor. Sorular ve cevaplar konuşma olarak saklanıyor. Ekranı Gün 25'te yapacağız.

Kod: [chat.py (API)](../../backend/app/api/v1/chat.py), [chat/service.py](../../backend/app/modules/chat/service.py), [answering/stream.py](../../backend/app/modules/answering/stream.py), [models/chat.py](../../backend/app/db/models/chat.py), [repositories/chat.py](../../backend/app/db/repositories/chat.py), [migrasyon](../../backend/migrations/versions/20261215_5b1e0c7d9a24_conversations.py). Testler: [test_chat_api.py](../../backend/tests/integration/test_chat_api.py), [test_chat_service.py](../../backend/tests/integration/test_chat_service.py), [test_answer_stream.py](../../backend/tests/unit/test_answer_stream.py). Karar: [ADR 14](../adr/0014-chat-stream.md).

## 1. Cevabı akıtmak: polling, WebSocket, SSE

Yerel model bir cevabı 5 ile 15 saniyede yazıyor. Bu süre boyunca boş ekran kötü bir deneyim. Kelimeleri yazıldıkça göstermek için üç yol var:

| Yol | Nasıl | Ne zaman |
|---|---|---|
| **Polling** | Tarayıcı her saniye "bitti mi?" diye sorar | Belge işleme gibi uzun ve seyrek değişen işler (Gün 11) |
| **WebSocket** | İki yönlü, sürekli açık bağlantı | İki taraf da sık konuşuyorsa: oyun, ortak düzenleme |
| **SSE (Server-Sent Events)** | Tek yönlü: sunucu, açık kalan HTTP cevabına olay yazar | Sunucu konuşur, tarayıcı dinler: tam bizim durumumuz |

SSE düz HTTP'dir. Cevabın türü `text/event-stream`, her olay bir veya birkaç `data:` satırı ve bir boş satırdır:

```
data: {"type":"retrieval","sources":[...]}

data: {"type":"token","text":"Kurul dokuz"}

data: {"type":"token","text":" üyedir [S1]."}

data: {"type":"citations","text":"Kurul dokuz üyedir [S1].","citations":[...]}

data: {"type":"done","message":{...}}
```

FastAPI'nin yeni sürümünde hazır SSE desteği var (`EventSourceResponse`). Endpoint bir **async generator** oluyor: her `yield` bir olay gönderiyor. FastAPI ayrıca 15 saniyede bir `: ping` yorumu yolluyor. Böylece aradaki proxy'ler sessiz bağlantıyı "ölü" sanıp kesmiyor.

**Neden POST?** Soru özel bir bilgi; GET'te adresin içinde olurdu, adresler de loglara yazılır. Tarayıcının hazır `EventSource` sınıfı yalnızca GET yapabildiği için web uygulaması akışı `fetch` ile okuyacak (Gün 25).

## 2. Olay türleri ve "discriminated union"

Her olayın `type` alanı var: `retrieval`, `token`, `citations`, `done`, `error`. Bir alanın değerine göre şekli değişen tipe **discriminated union** (ayırt edici alanlı birleşim) denir. Pydantic'te:

```python
ChatStreamEvent = Annotated[
    RetrievalEvent | TokenEvent | CitationsEvent | DoneEvent | ErrorEvent,
    Field(discriminator="type"),
]
```

Bu tip OpenAPI şemasına giriyor, `npm run generate` de TypeScript tiplerini üretiyor. Böylece frontend'de `if (event.type === "token")` dediğinde TypeScript `event.text`'in var olduğunu biliyor.

## 3. Akış başladıktan sonra HTTP durumu değişmez

HTTP cevabının ilk satırı durum kodudur (`200`, `404`). İlk bayt gittikten sonra durumu değiştirmenin yolu yok. Bu yüzden hata verebilecek her şeyi akıştan **önce** yapıyoruz:

| Kontrol | Hata |
|---|---|
| Model yok | `404 model_not_found` |
| Modelin API anahtarı yok | `503 model_unavailable` |
| Konuşma başkasının | `404 conversation_not_found` |
| Arama çalışmıyor | `503 search_unavailable` |
| Soru boş, çok uzun | `422` |

Bunları FastAPI'nin dependency'si (`start_chat`) yapıyor; dependency endpoint'ten önce çalışır. Akış başladıktan sonraki tek hata kaynağı model, onu da `error` olayıyla bildiriyoruz.

## 4. Ne zaman ne kaydediliyor?

```
arama → soru kaydedilir → model yazar → cevap kaydedilir → citations, done
```

- **Arama başarısızsa** hiçbir şey kaydedilmez; kullanıcı tekrar dener, yarım konuşma oluşmaz.
- **Model hata verirse** cevap `failed` olarak, o ana kadar yazılan metin ve hata koduyla kaydedilir.
- **Kullanıcı sayfayı kapatırsa** cevap `stopped` olarak, yazılan kısmıyla kaydedilir.
- **Cevap, göndermeden önce kaydedilir.** Tam o anda ayrılan kullanıcı da sonra konuşmada görür.

## 5. İptal (cancellation) ve shield

Kullanıcı sayfayı kapatınca bağlantı kopar; FastAPI cevabı üreten görevi **iptal eder**. Python'da iptal, görevin beklediği yerde (`await`) bir `CancelledError` fırlatır. Generator o sırada bir `yield`'da bekliyorsa ona `GeneratorExit` gelir. İkisini de yakalıyoruz:

```python
except (anyio.get_cancelled_exc_class(), GeneratorExit):
    await self._save(... "stopped" ...)
    raise
```

Bir sorun var: iptal edilmiş bir görevde `await` de iptal edilir, kayıt yapılamaz. Çözüm **shield** (kalkan): bu blok iptalden etkilenmez.

```python
with anyio.CancelScope(shield=True):
    saved = await anyio.to_thread.run_sync(self._write, message)
```

`raise` önemli: iptali yutmak, onu isteyen kodu (FastAPI) şaşırtır. Kaydı yapıp iptali yolumuza devam ettiriyoruz.

**`to_thread`:** veritabanı kodumuz senkron (Gün 1 kararı). Async kodun içinde senkron bir sorgu bütün sunucuyu bekletir; bu yüzden sorgu ayrı bir thread'de çalışıyor.

## 6. Alıntı satırlarını gizlemek: akış filtresi

Model `Kurul dokuz üyedir [S1].` yazıyor, sonra `---` ve `[S1] "dokuz üyeden oluşur"`. Son iki satır sunucu için; ekranda görünmemeli. Ama model yazarken bir satırın neye dönüşeceğini bilmiyoruz: `-` ile başlayan satır madde işareti de olabilir, ayırıcı da.

`VisibleText` sınıfı her satırı ilk birkaç karakterine bakarak karara bağlıyor:

| Satırın başı | Karar |
|---|---|
| `Kurul` | cevap: hemen göster |
| `--`, `**` | bekle: ayırıcı mı, kalın yazı mı? |
| `[S1] "` | bekle: alıntı satırı olabilir. Ardından normal bir satır gelirse göster |
| `NOT` (en başta) | bekle: `NOT_FOUND` mı? |
| `---` satırı bitti | dur: bundan sonrası gösterilmez |

Kural basit: **emin olana kadar tut, emin olunca göster.** En sonda `citations` olayı sunucunun ayrıştırdığı kesin metni getiriyor; ekran parçaları onunla değiştiriyor.

**Nasıl test ettik?** Gün 23'teki `parse_answer` zaten doğru metni biliyor. Test, 15 farklı model çıktısını her biçimde kesip (tek parça, karakter karakter, 50 rastgele kesim) filtreye veriyor ve sonucun `parse_answer` ile aynı olduğunu kontrol ediyor. Birçok girdi üzerinde "bu özellik her zaman doğru olmalı" diyen teste **property-based test** denir.

## 7. Veri modeli

```
conversations (id, workspace_id, user_id, title, document_ids, created_at, updated_at)
messages      (id, conversation_id, role, status, content, found,
               citations, sources, usage, model_id, prompt_version, prompt_sha256,
               error_code, created_at)
```

- **JSONB:** `citations`, `sources`, `usage` ayrı tablolar yerine JSON olarak saklanıyor. Hep mesajla birlikte okunuyorlar, tek tek sorgulanmıyorlar. Sorgulanacak hale gelirse (M4) tabloya çıkarılır.
- **Retrieval trace:** her cevap, modele verilen kaynakları (metinleri olmadan), modeli, prompt sürümünü ve parmak izini, token sayılarını ve süreleri saklıyor. Altı ay sonra "bu cevap neden böyle?" sorusu cevaplanabilir.
- **`clock_timestamp()` ve `now()`:** PostgreSQL'de `now()` işlemin (transaction) **başladığı** anı verir. Aynı işlemde yazılan iki mesaj aynı zamanı alır, sıraları kaybolur. `clock_timestamp()` gerçek saati verir. Testler her şeyi tek bir işlemde yaptığı için bu hatayı hemen gösterirdi.
- **Keyset pagination:** konuşma listesi belge listesiyle aynı cursor yöntemini kullanıyor (Gün 3).

## 8. Her soru kendi başına (stateless)

ChatGPT'de "peki ikincisi?" diye sorabilirsin, çünkü model önceki mesajları görür. Bizde görmüyor: her soru ayrı aranıyor ve cevaplanıyor. Bilinçli bir seçim:

- **Benchmark aynı şeyi ölçmeli.** M4'te ölçtüğümüz akış, chat'te çalışan akışla aynı olmalı (plan, kural 4). Geçmişi katarsak ölçtüğümüz şey değişir.
- **Doğru yöntem önce ölçülmeli.** Takip sorusu için yaygın çözüm **query rewriting**: soruyu konuşmayla birlikte bağımsız bir soruya çevirmek ("peki ikincisi?" yerine "kurulun ikinci görevi nedir?"). Bunun cevapları iyileştirip iyileştirmediğini benchmark gösterecek.

Bedeli: takip soruları şimdilik anlaşılmıyor. ADR 14'te yazılı.

## 9. Gizlilik

- **Konuşma yalnızca sahibine görünür.** Aynı workspace'teki başka bir üye ne listede görür ne de adresle açabilir. Bunu izolasyon testi her endpoint için kontrol ediyor (izolasyon fikri Gün 2'de); yeni endpoint'ler teste kendiliğinden girdi.
- **Sağlayıcının hata mesajı kullanıcıya gitmiyor.** Mesaj bir iç adres (`10.0.0.5`) veya prompt'un bir parçasını içerebilir. Kullanıcı sabit bir kod görüyor (`model_unavailable`); logda yalnızca hata türü var. Bir test, iç adresin cevapta geçmediğini kontrol ediyor.

## 10. Testte bağımlılık değiştirmek

Testler gerçek model, embedding servisi ya da ikinci bir veritabanı bağlantısı kullanmıyor. FastAPI'nin `dependency_overrides`'ı ile üçünü de değiştiriyoruz:

```python
app.dependency_overrides[get_embedder] = Embedder               # sabit vektör
app.dependency_overrides[get_provider_factory] = lambda: fake    # Gün 22'deki sahte model
app.dependency_overrides[get_session_opener] = lambda: lambda: nullcontext(db)
```

Sonuncusu ilginç: cevap akış sırasında **ayrı** bir veritabanı oturumuyla kaydediliyor, çünkü isteğin kendi oturumu akış bitmeden kapanabiliyor. Testte o ayrı oturum yerine testin oturumunu veriyoruz; böylece test bitince her şey geri alınıyor.

**Mutation testing (elle, Gün 2'deki gibi):** "stopped" kaydını geçici olarak sildik, testleri çalıştırdık: iki test kırıldı. Yani testler bu davranışı gerçekten koruyor. Sonra kodu geri koyduk.

## 11. Gerçek modelle ilk deneme

Akış Ollama'daki `qwen2.5:0.5b` ile uçtan uca denendi: `retrieval` 0,1 saniyede, ilk `token` 3,4 saniyede (modelin belleğe yüklenmesi dahil), sonra kelimeler 10 ms arayla geldi. Cevabın kendisi kötüydü: 0,5 milyar parametreli model, prompt'taki örnek alıntıyı kopyaladı. Akış doğru çalışıyor; model seçimi Gün 26'nın işi.

## Kendin dene

İmajı yenile (yeni tablolar `migrate` servisiyle kendiliğinden kurulur):

```powershell
docker compose up --build -d
```

Token'ı ve workspace kimliğini `seed-dev` verir (README). Aşağıdaki satırlar ikisini onun çıktısından alır; elle bir şey yapıştırman gerekmez. Sonra soruyu gönderir (`-N`: gelen her parçayı hemen yaz):

```powershell
$API = "http://127.0.0.1:8000/api/v1"
$seed = docker compose exec -T api python -m app.cli seed-dev
$TOKEN = ($seed | Select-String "^token:").Line.Trim().Split()[-1]
$WS = ($seed | Select-String "^workspace:").Line.Trim().Split()[-1]
$Q = "$env:TEMP\q.json"
[IO.File]::WriteAllText($Q, '{"question": "Projenin amacı nedir?", "model_id": "local"}')
curl.exe -N -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" --data-binary "@$Q" "$API/workspaces/$WS/chat"
```

- Soru bir dosyadan gidiyor, çünkü PowerShell komut satırındaki Türkçe karakterleri ve tırnakları curl'e bozarak verebiliyor. `WriteAllText` dosyayı UTF-8 yazar. Dosya geçici klasörde duruyor, repoya girmiyor.
- `-T`: komutun çıktısı terminal biçimi olmadan gelir, satır sonlarında fazladan karakter olmaz.
- `curl: (3) URL rejected: Bad path` görürsen `$WS` hâlâ `<workspace id>` gibi bir yer tutucu demektir: `<` ve `>` adreste geçemez.

1. Olayların sırasını izle: `retrieval` ne kadar sürede geldi, ilk `token` ne kadar sonra?
2. `retrieval` olayındaki `conversation.id`'yi alıp `"conversation_id"` ile ikinci bir soru sor. Sonra `GET $API/conversations/<id>` ile konuşmayı aç: dört mesaj var mı?
3. Cevap yazılırken `Ctrl+C` ile kes. Konuşmayı tekrar aç: son mesajın `status`'u ne?
4. `"model_id": "yok"` gönder. Akış mı geliyor, HTTP hatası mı? Neden?

## Sorular

1. Polling, WebSocket ve SSE arasındaki fark nedir? Burada neden SSE?
2. Soru neden GET adresinde değil de POST gövdesinde?
3. Akış başladıktan sonra neden `404` dönemeyiz? Bunun için kodu nasıl düzenledik?
4. Kullanıcı sayfayı kapatınca sunucuda ne olur? `shield` olmasaydı ne olurdu?
5. Filtre `[S1] "..."` ile başlayan bir satırı neden hemen göstermiyor? Bu satır ne zaman gösterilir?
6. `now()` ile `clock_timestamp()` arasındaki fark nedir? Mesajlarda neden ikincisini kullandık?
7. Model neden önceki soruları görmüyor? Bunun bedeli ve kazancı ne?
8. Sağlayıcının hata mesajını kullanıcıya neden göstermiyoruz?
9. Property-based test nedir? Filtreyi nasıl test ettik?
