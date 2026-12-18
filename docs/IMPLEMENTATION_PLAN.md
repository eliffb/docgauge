# DocGauge: Uygulama Planı

Sürüm 1.1 · 14 Aralık 2026 · Architecture v1.0 taslağının yerine geçer

DocGauge, belgelerden kaynak göstererek cevap üreten ve bu işi yapan model ile retrieval konfigürasyonlarını aynı koşullarda ölçen açık kaynak bir platformdur.

**Varsayımlar:** tek geliştirici, haftada yaklaşık 25 saat, toplam 11 hafta. Daha az vakit varsa süreler uzar, sıra değişmez.

**Geliştirme makinesi:** Windows 11, i7-11800H, 32 GB RAM, RTX 3060 Laptop (6 GB VRAM), WSL2 + Ubuntu, Docker, uv, Python 3.12, Node 24, Ollama ve GitHub CLI kurulu.

---

## 1. İlk plana göre değişenler

Modüler monolit, ayrı worker, provider soyutlaması, pgvector ve "Kubernetes yok, LangChain merkezde değil" kararları aynen duruyor. Aşağıdakiler değişti.

### 1.1 Teknoloji

| İlk plan | Yeni karar | Neden |
|---|---|---|
| PyMuPDF | **pypdfium2** | PyMuPDF AGPL veya ticari lisanslıdır. Projeyi Apache-2.0 ile yayımlamak için izin verici lisanslı pypdfium2 daha uygun. |
| Celery'yi Windows'ta çalıştırmak | **Worker yalnızca Docker'da** | Celery Windows'u desteklemiyor, prefork havuzu sorun çıkarıyor. API Windows'ta, worker Linux container'da çalışır. |
| S3 uyumlu storage (belirsiz) | **Önce dosya sistemi adapter'ı, M5'te S3** | Alışılmış seçenek olan MinIO'nun topluluk deposu Şubat 2026'da arşivlendi. Interface baştan var, S3 sunucusu M5'te seçilir (ilk aday SeaweedFS). |
| vLLM | **Geliştirmede Ollama, vLLM opsiyonel** | 6 GB VRAM'de vLLM'in faydası sınırlı. İkisi de OpenAI uyumlu API sunduğu için geçiş yalnızca `base_url` değişikliğidir. |
| `openai.py` + `local.py` | **Tek `openai_compatible.py`** + `anthropic.py` | OpenAI, Ollama ve vLLM aynı adapter'ı kullanır. Interface'i asıl sınayan, farklı API yapısına sahip Anthropic adapter'ıdır. |
| Embedding ve reranker backend içinde | **Ayrı `inference` container'ı** | Sorgu embedding'i API'de, belge embedding'i worker'da gerekir. PyTorch'u ikisine de koymak imajları şişirir ve modeli iki kez VRAM'e yükler. |
| pip + `\` ile komut | **uv + `uv.lock`** | `\` PowerShell'de satır devamı değildir, ilk plandaki komut hata verir. uv ayrıca bağımlılıkları kilitler. |

### 1.2 Tasarım hataları

| Sorun | Düzeltme |
|---|---|
| Upload iki farklı şekilde tarif edilmiş: signed URL ve API üzerinden upload | v0.1'de API üzerinden stream edilen multipart upload. Checksum ve dosya doğrulaması böylece sunucuda yapılır. Signed URL M5'te eklenir. |
| `UNIQUE(document_id, chunk_index)` bir belgenin tek chunking ayarıyla indekslenmesine izin veriyor | Chunk'lar belgeye değil `document_indexes` kaydına bağlanır. Farklı chunking ve embedding ayarları yan yana durur, benchmark bunları karşılaştırabilir. |
| `benchmark_results` hangi retrieval stratejisinin kullanıldığını tutmuyor | `experiment → run → result` hiyerarşisi. Her run tek bir konfigürasyondur. |
| `users` tablosu SQL'de yok, `processing_jobs` belge silmeyi engelliyor, checksum'da unique yok | Şema düzeltildi (Bölüm 4). |
| Belge durumu ile işlem adımı karışık | `documents.status` (4 değer) ve `processing_jobs.stage` ayrıldı. |
| Workspace izolasyonu kritik test sayılmış ama sprintte kimlik doğrulama yok | Yetki kontrolü ilk sprintte, token CLI ile üretilir. Login ekranı sonra. |
| Beklenen kanıt chunk ID ile eşleşirse chunking değişince veri seti bozulur | Kanıt **sayfa numarası + alıntı** olarak tutulur. |
| "Multimodal" deniyor ama akış yalnızca metin | Kapsam somutlaştı: tablo çıkarımı (M1) ve sayfa görüntüsünü vision modele verme (M3). |

### 1.3 İsim

Proje adı **DocGauge**. İlk isim olan DocBench, neredeyse aynı konudaki *DOCBENCH: A Benchmark for Evaluating LLM-based Document Reading Systems* (arXiv 2407.10701) çalışmasıyla çakıştığı için bırakıldı.

14 Aralık 2026 kontrolü: GitHub hesabı, PyPI ve `docgauge.dev` boş görünüyor. npm'deki `docgauge` (boş yer tutucu paket) ve `docgauge.com` başkasına ait. Marka sicilleri kontrol edilmedi.

---

## 2. Mimari

```mermaid
flowchart LR
    UI[Next.js] -->|REST + SSE| API[FastAPI]
    API --> PG[(PostgreSQL + pgvector)]
    API --> ST[(Storage)]
    API -->|görev| R[(Redis)]
    R --> W[Celery worker]
    B[Celery beat] --> R
    W --> PG
    W --> ST
    API -->|embed, rerank| INF[inference]
    W -->|embed| INF
    API --> LLM[Ollama / OpenAI / Anthropic]
    W -->|benchmark| LLM
```

| Process | Nerede çalışır | Görev |
|---|---|---|
| `api` | Geliştirmede Windows, CI ve demoda Docker | HTTP, yetki, chat streaming |
| `worker` | Docker | Belge işleme ve benchmark, ayrı kuyruklar (`documents`, `benchmarks`) |
| `beat` | Docker | Takılan işleri bulup yeniden kuyruğa alma |
| `inference` | Docker, M2'den itibaren | `/embed` ve `/rerank` |
| `postgres`, `redis` | Docker | Veri ve kuyruk |
| Ollama | Windows | Container'lardan `host.docker.internal:11434` |

### Bağımlılık kuralları

1. `api/` ve `workers/` yalnızca `modules/` içindeki servisleri çağırır, iş mantığı içermez.
2. `modules/` FastAPI veya Celery import etmez.
3. `generation`, `retrieval` modülünü çağırmaz; kendisine verilen chunk listesini alır. İkisini `modules/qa/` birleştirir. Böylece benchmark, generation'ı retrieval'dan bağımsız ölçebilir.
4. Chat ve benchmark **aynı** `qa` pipeline'ını kullanır. Aksi halde benchmark gerçek ürünü ölçmez.

İlk iki kural CI'da `import-linter` ile denetlenir.

### Sync ve async

- Veritabanı katmanı **sync**: SQLAlchemy 2 + psycopg 3. API ve worker aynı repository kodunu kullanır.
- Normal endpoint'ler `def` ile yazılır, FastAPI bunları threadpool'da çalıştırır.
- LLM provider'ları **async**. Chat endpoint'i `async def` olur ve DB işlerini `run_in_threadpool` ile yapar.
- Benchmark görevi `asyncio.run` ve semaphore ile sınırlı paralellikte çalışır.

### Klasör yapısı

```
docgauge/
├── backend/
│   ├── app/
│   │   ├── main.py  config.py  cli.py
│   │   ├── api/
│   │   │   ├── deps.py              # kullanıcı, workspace, DB session
│   │   │   └── v1/                  # documents, jobs, retrieval, chat, benchmarks, health
│   │   ├── core/                    # security, exceptions, logging
│   │   ├── db/                      # session, models/, repositories/
│   │   ├── storage/                 # base, filesystem, s3 (M5)
│   │   ├── modules/
│   │   │   ├── documents/           # service, parsers/, ocr, chunker, processor
│   │   │   ├── retrieval/           # dense, sparse, fusion, rerank
│   │   │   ├── generation/          # prompts/, context, citations
│   │   │   ├── qa/                  # retrieval + generation
│   │   │   ├── providers/           # llm: base, openai_compatible, anthropic, fake
│   │   │   │                        # embedding: base, inference_client, fake
│   │   │   └── evaluation/          # runner, metrics/, judge, stats, reports
│   │   └── workers/                 # celery_app, document_tasks, benchmark_tasks, sweeper
│   ├── tests/                       # unit/, integration/, e2e/, fixtures/
│   ├── migrations/
│   ├── Dockerfile  pyproject.toml  uv.lock
├── inference/                       # küçük FastAPI servisi, kendi bağımlılıkları
├── frontend/
├── datasets/                        # manifest, sorular, indirme scriptleri (PDF yok)
├── experiments/                     # YAML deney tanımları ve rapor çıktıları
├── docs/adr/                        # mimari karar kayıtları
├── .github/workflows/
├── docker-compose.yml
└── README.md
```

Klasörler ihtiyaç doğunca açılır, boş modül dosyası eklenmez.

---

## 3. Temel sözleşmeler

### LLM provider

İlk taslaktaki `generate(prompt, model, temperature)` chat geçmişi, streaming ve görsel girdi için yetersizdi.

```python
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Literal, Protocol


@dataclass(frozen=True)
class TextPart:
    text: str


@dataclass(frozen=True)
class ImagePart:
    data: bytes
    mime_type: str


@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant"]
    parts: list[TextPart | ImagePart]


@dataclass(frozen=True)
class GenerationRequest:
    model: str
    messages: list[Message]
    max_output_tokens: int
    temperature: float | None = None      # None: gönderme
    extra: dict = field(default_factory=dict)


@dataclass(frozen=True)
class GenerationResult:
    content: str
    served_model: str                     # API'nin bildirdiği gerçek model
    finish_reason: str
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: float
    time_to_first_token_ms: float | None


@dataclass(frozen=True)
class StreamEvent:
    delta: str = ""
    result: GenerationResult | None = None  # yalnızca son olayda dolu


class LLMProvider(Protocol):
    async def generate(self, request: GenerationRequest) -> GenerationResult: ...
    def stream(self, request: GenerationRequest) -> AsyncIterator[StreamEvent]: ...
    async def health_check(self) -> bool: ...
```

- **`temperature` opsiyoneldir.** Bazı güncel modeller bu parametreyi reddeder. Desteklenmeyen ayar sessizce atılmaz, konfigürasyon doğrulamasında hata verir.
- **Maliyeti provider hesaplamaz.** Tarihli bir fiyat tablosundan ayrı bir fonksiyon hesaplar. Fiyatı bilinmeyen model için sonuç `0` değil `null` olur.
- **Hatalar ortak tiplere çevrilir:** `RateLimited`, `ProviderUnavailable`, `ContextTooLong`, `InvalidRequest`. Yalnızca ilk ikisi tekrar denenir.
- **`FakeLLMProvider`** testlerde kullanılır. CI ücretli API çağırmaz.

### Embedding ve parser

```python
class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class DocumentParser(Protocol):
    name: str
    version: str
    def parse(self, path: Path) -> Iterator[ParsedPage]: ...
```

`bge-m3` soru ve belge için önek istemediğinden tek fonksiyon yeterli. E5 gibi farklı önek isteyen bir model denenirse soru ve belge ayrılır.

### Konfigürasyon hash'i

İndeksleme ayarı (parser, OCR, chunker, embedding modeli ve sürümleri) sıralı JSON'a çevrilip SHA-256 ile özetlenir. Aynı belge ve aynı hash ikinci kez işlenmez. Parser veya chunker davranışı değişince sürüm sabiti elle artırılır.

---

## 4. Veritabanı

Tablolar ihtiyaç duyuldukları milestone'un migration'ında oluşturulur.

### M1 şeması

```sql
CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email TEXT NOT NULL,
    password_hash TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX uq_users_email ON users (lower(email));

CREATE TABLE workspaces (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(120) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE workspace_members (
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role VARCHAR(20) NOT NULL DEFAULT 'member' CHECK (role IN ('owner', 'member')),
    PRIMARY KEY (workspace_id, user_id)
);
CREATE INDEX ix_members_user ON workspace_members (user_id);

CREATE TABLE documents (
    id UUID PRIMARY KEY,                       -- uygulama üretir, storage_key içinde geçer
    workspace_id UUID NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    storage_key TEXT NOT NULL UNIQUE,
    mime_type VARCHAR(100) NOT NULL,
    file_size BIGINT NOT NULL CHECK (file_size > 0),
    checksum CHAR(64) NOT NULL,
    page_count INTEGER,
    status VARCHAR(20) NOT NULL DEFAULT 'uploaded'
        CHECK (status IN ('uploaded', 'processing', 'ready', 'failed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, checksum)
);
CREATE INDEX ix_documents_listing ON documents (workspace_id, created_at DESC, id);

CREATE TABLE document_pages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL CHECK (page_number >= 1),
    extracted_text TEXT NOT NULL DEFAULT '',
    extraction_method VARCHAR(20) NOT NULL,    -- native | ocr | none
    char_count INTEGER NOT NULL DEFAULT 0,
    layout_data JSONB NOT NULL DEFAULT '{}',
    UNIQUE (document_id, page_number)
);

CREATE TABLE processing_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    config_hash CHAR(64) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    stage VARCHAR(30),                         -- extracting | ocr | chunking | embedding
    attempts INTEGER NOT NULL DEFAULT 0,
    pages_done INTEGER NOT NULL DEFAULT 0,     -- ilerleme
    pages_total INTEGER,
    available_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    dispatched_at TIMESTAMPTZ,                 -- son kuyruk mesajı, NULL: sweeper göndermeli
    lease_expires_at TIMESTAMPTZ,
    error_code VARCHAR(50),
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ
);
CREATE UNIQUE INDEX uq_active_job ON processing_jobs (document_id, config_hash)
    WHERE status IN ('queued', 'running');
CREATE INDEX ix_jobs_sweep ON processing_jobs (status, available_at);
```

`document_pages (document_id, ...)` için ayrı indeks yok; unique kısıtı bunu zaten karşılıyor.

### Sonraki milestone'lar

| M | Tablo | Önemli alan ve kısıtlar |
|---|---|---|
| M2 | `pipeline_configs` | `config_hash` UNIQUE, `config` JSONB |
| M2 | `document_indexes` | `document_id`, `pipeline_config_id`, `language`; UNIQUE(ikisi). Durum alanı yok: job sonucuyla aynı transaction'da yazılır, satır varsa indeks tamdır |
| M2 | `document_chunks` | `document_index_id`, `chunk_index`, `content`, `heading_path`, `page_start`, `page_end`, `search_vector`; UNIQUE(`document_index_id`, `chunk_index`) |
| M2 | `chunk_embeddings_1024` | `chunk_id` PK, `embedding vector(1024)` |
| M3 | `conversations`, `messages` | Mesajda `citations`, `usage`, `retrieval_trace`, `prompt_version` |
| M3 | `model_configs` | `provider`, `model_name`, `params`, `secret_ref` (yalnızca ortam değişkeninin **adı**) |
| M4 | `datasets` | UNIQUE(`workspace_id`, `name`, `version`), `content_hash`, yayımlanınca değişmez |
| M4 | `evaluation_cases` | `split` (dev/test), `question_type`, `answerable`, `expected_answer`, `answer_format`, `expected_evidence` `[{page, quote}]` |
| M4 | `benchmark_experiments` | Deney tanımı, `git_sha`, `budget_usd` |
| M4 | `benchmark_runs` | Tek konfigürasyon: pipeline + retrieval + model + prompt sürümü, çalışma anındaki tam snapshot |
| M4 | `benchmark_results` | UNIQUE(`run_id`, `evaluation_case_id`, `repeat_index`), ham cevap, `retrieved_chunks`, `metrics`, `error` |

- **Embedding boyutu:** her boyut için ayrı tablo. Aynı boyuttaki modeller `document_indexes` ile ayrılır. 2.000 boyutu aşan model gelirse `halfvec` kullanılır.
- **Vektör indeksi:** tek belgede arama en fazla birkaç bin chunk tarar; bu ölçekte tam tarama hızlıdır ve recall kaybı yoktur. HNSW, workspace geneli arama yavaşladığı **ölçüldüğünde** ve pgvector 0.8+ iterative scan ile eklenir.

---

## 5. Kritik akışlar

### 5.1 Upload

1. Workspace üyeliğini kontrol et.
2. Dosyayı geçici dosyaya stream ederken SHA-256 hesapla. Limit (50 MB) aşılınca hemen kes: `413`.
3. `%PDF-` imzasını kontrol et. İstemcinin gönderdiği MIME tipine güvenme: `415`.
4. Dosyayı `{workspace_id}/{document_id}/original.pdf` anahtarıyla kaydet. Kullanıcının dosya adı yola **girmez**.
5. Tek transaction'da belgeyi (`ON CONFLICT (workspace_id, checksum) DO NOTHING`) ve job'ı ekle.
6. Çakışma varsa az önce yazılan dosyayı sil, mevcut belgeyi `200` ve `duplicate: true` ile döndür.
7. Commit sonrası Celery'ye yalnızca `job_id` gönder, `202` dön. Redis kapalıysa job `queued` kalır ve sweeper gönderir.

### 5.2 Dayanıklı işleme

İşin doğruluk kaynağı Celery değil **PostgreSQL'deki job satırıdır**. Celery yalnızca tetikleyicidir, mesaj iki kez gelebilir.

```sql
UPDATE processing_jobs
SET status = 'running', attempts = attempts + 1,
    started_at = coalesce(started_at, now()), lease_expires_at = now() + interval '2 minutes'
WHERE id = :job_id
  AND status = 'queued' AND available_at <= now()
RETURNING attempts;
```

- Satır dönmezse işi başkası almıştır, görev sessizce biter.
- Worker, lease süresinin üçte biri geçtikçe sayfa aralarında lease'i uzatır.
- Sayfalar tek transaction'da silinip yeniden yazılır. Son yazma `attempts` değerini de kontrol eder; lease'ini kaybetmiş eski worker sonucu ezemez.
- **Geçici hata** (DB, storage, inference): artan gecikmeyle en fazla 3 deneme. **Kalıcı hata** (bozuk veya şifreli PDF): tekrar denenmez, `failed` ve anlaşılır `error_code`.
- **Sweeper** 30 saniyede bir çalışır: lease'i dolmuş `running` işleri `queued` yapar (deneme hakkı bitenleri `failed`), mesajı olmayan veya 10 dakikadır alınmayan `queued` işleri kuyruğa gönderir.
- Celery: `task_acks_late=True`, `worker_prefetch_multiplier=1`, görev süre limiti 60 dk (500 sayfalık taramanın OCR'ı için), `visibility_timeout` bundan uzun (90 dk). `task_reject_on_worker_lost` kullanılmaz: çöken işi sweeper toparlar.

Kod yazarken iki tuzak: PDF metnindeki `\x00` karakterini PostgreSQL kabul etmez, temizlenmeli. PDFium thread-safe değildir, parse işi prefork process içinde tek thread'de yapılmalı.

### 5.3 Parsing ve OCR

1. pypdfium2 her sayfanın metnini çıkarır.
2. Metni olmayan sayfa ve 20 karakterden az metni olup görüntü içeren sayfa 300 DPI görüntüye çevrilip Tesseract `tur+eng` ile okunur. Metin bulunamayan sayfa `none` olarak işaretlenir. Sayfa başına süre sınırı 60 saniye.
3. Docling ikinci parser'dır; tabloları Markdown'a çevirir, başlıkları ve okuma sırasını verir. CPU'da yavaş olduğu için konfigürasyonla seçilir. Sayfa sayfa çalışır; okuyamadığı sayfa pdfium ile okunur. Ayrı ve büyük bir worker imajı gerektirir (`docker-compose.docling.yml`).

pypdfium2 ile Docling arasındaki kalite farkı bir varsayım değil, M4'te ölçülecek ilk deneylerden biridir.

### 5.4 Retrieval

| Adım | Başlangıç ayarı |
|---|---|
| Chunking | Başlıkta ve cümle sonunda bölünür. En fazla 1.300 karakter, 200 karakter örtüşme (`bge-m3` ile ölçüldü: yaklaşık 400 ve 60 token). Sığan tablo bölünmez, sığmayan tablo satır aralarından bölünür ve başlık satırı her parçada tekrarlanır |
| Dense | `BAAI/bge-m3` (1024 boyut, Türkçe + İngilizce), cosine, ilk 30 |
| Sparse | PostgreSQL full-text search, `ts_rank` ile sıralı, ilk 30 |
| Birleştirme | Reciprocal Rank Fusion, `k = 60` |
| Rerank | `BAAI/bge-reranker-v2-m3`, ilk 30 aday. Yalnızca GPU'da; kuruluysa arama ekranında varsayılan açık (30 aday: GPU 0,56 sn, CPU 21,6 sn) |

- PostgreSQL `ts_rank` ve `ts_rank_cd` **BM25 değildir**. README ve raporlarda "Postgres FTS" yazılır. BM25 yalnızca ölçüm seçeneği.
- Full-text dili belgeye göre `turkish`, `english` veya `simple` seçilir. Türkçe `I/ı` dönüşümü ayrıca yapılır, soru ile belge aynı adımlardan geçer.
- Gün 21'de `mini` setinde (32 soru) ölçüldü: hibrit Recall@5 96,9, dense 92,2; rerank ile 100. `Qwen3-Embedding-0.6B` `bge-m3`'ten iyi değildi. Kararlar [ADR 11](adr/0011-retrieval-settings.md)'de.
- Yetki filtresi (`workspace_id`) retrieval SQL'inin içindedir, sonradan uygulanmaz.
- `inference` varsayılan olarak CPU'da, `docker-compose.gpu.yml` ile GPU'da çalışır (embedding saniyede 1,5 yerine 50 parça). Embedding ve reranker birlikte 2,4 GB VRAM kullanıyor; 6 GB'lık kartta yerel LLM'e yaklaşık 3,5 GB kalıyor. M3'te model buna göre seçilir.

### 5.5 Cevap ve kaynak doğrulama

1. Chunk'lar prompt'a `[S1]`, `[S2]` etiketleriyle girer. Model UUID görmez.
2. Model cevabında etiketi ve kısa bir alıntıyı verir.
3. Sunucu etiketin gerçekten verildiğini ve alıntının chunk metninde geçtiğini kontrol eder (boşluk, tire ve Unicode normalizasyonundan sonra).
4. Geçen kaynak `verified: true` olur ve sayfaya bağlanır. Geçmeyen kaynak gizlenmez, arayüzde "doğrulanamadı" görünür ve metriğe girer.
5. Kanıt yoksa model "belgede bulunamadı" der.

Bu kontrol alıntının gerçek olduğunu kanıtlar, cevabı **desteklediğini** kanıtlamaz. Desteklemeyi M4'teki değerlendirme ölçer.

SSE olayları: `retrieval`, `token`, `citations`, `done`, `error`.

Ollama tuzağı: context varsayılanı küçüktür ve fazlası **sessizce kesilir**. `OLLAMA_CONTEXT_LENGTH` açıkça ayarlanmalı, pipeline prompt uzunluğunu önceden kontrol etmeli. Aksi halde yerel model haksız yere kötü görünür.

---

## 6. API

Tüm yollar `/api/v1` altında. Listeler cursor ile sayfalanır. Hatalar tek formattadır (RFC 9457 `application/problem+json`). Başka workspace'in kaydı `403` değil `404` döner, varlığı sızdırılmaz.

| M | Endpoint | Not |
|---|---|---|
| M1 | `GET /health/live`, `GET /health/ready` | `ready`, DB ve Redis'i kontrol eder |
| M1 | `POST /workspaces/{wid}/documents` | Multipart, `202`; tekrar ise `200` |
| M1 | `GET /workspaces/{wid}/documents` | Durum filtresi, cursor |
| M1 | `GET`, `DELETE /documents/{id}` | Silme dosyayı da kaldırır |
| M1 | `GET /documents/{id}/pages`, `GET /documents/{id}/file` | PDF görüntüleyici için; sayfalar `from_page`/`next_page` ile, dosya `Range` destekli |
| M1 | `POST /documents/{id}/process` | `failed` veya eski ayarla işlenmiş belge; yeni job açar, değilse `409` |
| M1 | `GET /jobs/{id}` | Durum, adım, deneme, hata |
| M1 | `GET /me` | Kullanıcı ve workspace'leri (Gün 2) |
| M1 | `POST /auth/login` | 8 saatlik token; 15 dakikada hesap başına 10, adres başına 100 hatalı denemeden sonra `429` |
| M2 | `POST /workspaces/{wid}/search` | Adım adım skorlarla; `mode`: `hybrid`, `dense`, `sparse`; `rerank` |
| M3 | `POST /workspaces/{wid}/chat`, `GET /workspaces/{wid}/conversations`, `GET`, `DELETE /conversations/{id}` | Chat SSE; konuşma yalnızca sahibine görünür |
| M3 | `GET /models`, `POST /models/{id}/health` | Modeller sunucu konfigürasyonundan |
| M4 | `POST`, `GET /workspaces/{wid}/datasets`, `GET /datasets/{id}`, `POST /datasets/{id}/cases:import`, `POST /datasets/{id}/publish` | JSONL import, hepsi ya da hiçbiri; yayımlanan veri seti değişmez |
| M4 | `POST /workspaces/{wid}/experiments`, `GET /experiments/{id}`, `GET /experiments/{id}/results` | `dry_run` maliyet tahmini verir; ücretli modelde `budget_usd` zorunlu |
| M4 | `POST /experiments/{id}/cancel` (Gün 31), `GET /experiments/compare` | |

İlk plandan çıkanlar: `/upload-complete` (signed URL ile M5'e kaldı), `/documents/{id}/status` ve `/documents/{id}/processing` (`/jobs/{id}` ve belge detayıyla aynı bilgi), `/retrieval/compare` (deney altyapısı yapıyor).

---

## 7. Yol haritası

| Milestone | Hafta | Sonunda çalışan şey | Sürüm |
|---|---|---|---|
| **M1** Ingestion | 1-3 | PDF yükle, işle, sayfa metnini arayüzde gör | v0.1 |
| **M2** Retrieval | 4-5 | Belgede hibrit arama, ölçülmüş ilk recall değerleri | v0.2 |
| **M3** Grounded QA | 6-7 | Kaynak gösteren chat, tıklanınca sayfaya giden arayüz | v0.3 |
| **M4** Benchmark | 8-10 | İki dilli veri seti, deney runner'ı, gerçek sonuç raporu | v0.4 |
| **M5** Yayın | 11 | Canlı demo, gözlemlenebilirlik, dokümantasyon | v1.0 |

**Zaman daralırsa** şu sırayla kes: M5'te S3, M3'te sayfa görüntüsü, dashboard'daki grafikler (Markdown rapor kalır). **Kesme:** kaynak doğrulama, veri seti kalitesi, testler. Projeyi ayrıştıran kısımlar bunlar.

---

## 8. Sprint 1 (7 gün): ingestion pipeline

Hedef: API'den yüklenen bir PDF'in, worker çökse bile, sayfa metinlerinin veritabanına yazılması. Arayüz, OCR ve Docling bu sprintte yok.

### Gün 1: Temel
- [x] GitHub reposu
- [x] Apache-2.0 lisansı, `.gitignore`, `.env.example`
- [x] `uv` projesi, Python 3.12, ruff, mypy, pytest
- [x] Compose: `pgvector/pgvector:pg17`, `redis:7`, healthcheck ve volume
- [x] Pydantic settings, `/health/live`, `/health/ready`
- [x] GitHub Actions: lint, type check, test

**Bitti sayılır:** temiz klonda README'deki komutlarla API açılıyor, CI yeşil.

### Gün 2: Veritabanı ve yetki
- [x] SQLAlchemy modelleri ve ilk Alembic migration'ı (Bölüm 4, M1)
- [x] Workspace ve belge repository'leri
- [x] JWT doğrulama, `get_current_user`, `require_workspace_member`
- [x] CLI: `python -m app.cli seed-dev` kullanıcı, workspace ve token üretir

**Bitti sayılır:** migration boş DB'de `upgrade → downgrade → upgrade` geçiyor. Entegrasyon testleri SQLite değil gerçek PostgreSQL kullanıyor.

### Gün 3: Upload
- [x] `Storage` interface'i ve dosya sistemi adapter'ı
- [x] Upload akışı (5.1), problem+json hata formatı
- [x] Liste, detay, silme endpoint'leri

**Bitti sayılır:** aynı dosyanın 10 eşzamanlı upload'ı tek belge kaydı ve tek dosya bırakıyor. Büyük ve sahte PDF'ler reddediliyor.

### Gün 4: PDF işleme
- [x] `DocumentParser` interface'i, pypdfium2 implementasyonu
- [x] Sayfa metni, boş sayfa tespiti, `\x00` temizliği, sayfa limiti (500)
- [x] Test PDF'leri: Türkçe karakterli, boş sayfalı, taranmış, bozuk, şifreli

**Bitti sayılır:** parser Celery olmadan test ediliyor, her bozuk girdi belirli bir `error_code` üretiyor.

### Gün 5: Worker
- [x] Celery uygulaması, worker ve beat container'ları, paylaşılan storage volume'u
- [x] Job alma, lease, retry ve sweeper (5.2)
- [x] `job_id` ve `document_id` içeren JSON loglar

**Bitti sayılır:** yüklenen belge kendiliğinden `ready` oluyor.

### Gün 6: Dayanıklılık testleri
- [x] İş sürerken `docker kill` ile worker'ı öldür; iş tekrar alınıp tamamlanıyor, sayfalar çiftlenmiyor
- [x] Redis kapalıyken upload; Redis gelince iş tamamlanıyor
- [x] Aynı görev mesajı iki kez gönderiliyor; tek sonuç
- [x] Workspace izolasyonu: ID alan **her** endpoint için başka kullanıcıyla `404`
- [x] `pages`, `file`, `process` ve `jobs` endpoint'leri

### Gün 7: Birleştirme ve tampon
- [x] Compose üzerinde uçtan uca test, CI'a ekleme
- [x] README: ne yapar, mimari, kurulum, API örnekleri
- [x] İlk ADR'ler: PostgreSQL job kaydı, pypdfium2, modüler monolit
- [x] Geciken işler

**Sprint kabul senaryosu:** temiz klon → `docker compose up` → `seed-dev` → 100 sayfalık PDF yükle → işleme sırasında worker'ı öldür → belge yine de `ready`, 100 sayfa kaydı var, çift kayıt yok.

---

## 9. Sonraki milestone'ların işleri

### M1 devamı: Sprint 2 ve 3 (hafta 2-3)

- [x] **Gün 8, OCR:** Tesseract `tur+eng`, taranmış sayfa tespiti, süre ve piksel sınırı, uçtan uca test
- [x] **Gün 9, Giriş:** argon2 ile parola hash'i, `POST /auth/login`, deneme sınırı, `create-user` ve `set-password` komutları
- [x] **Gün 10, Arayüz temeli:** Next.js, token'ı httpOnly cookie'de tutma, gerçek istemci adresini API'ye güvenli iletme, OpenAPI şemasından üretilen TypeScript tipleri, giriş ekranı, CI
- [x] **Gün 11, Belgeler:** liste, sürükle bırak upload, durum takibi
- [x] **Gün 12, Görüntüleme:** PDF ve sayfa metni yan yana
- [x] **Gün 13, Docling:** ikinci parser, tablo ve başlık çıkarımı
- [x] **Gün 14:** Playwright tarayıcı testleri, CI, belgeler

**Çıkış:** taranmış Türkçe bir PDF tarayıcıdan yüklenip metni okunabiliyor.

### M2: Retrieval (hafta 4-5)

- [x] **Gün 15, Chunking:** `pipeline_configs`, `document_indexes`, `document_chunks` tabloları, chunker, worker'a bağlama
- [x] **Gün 16, Embedding:** `inference` servisi (`/embed`, `bge-m3`), `chunk_embeddings_1024`, worker'da embedding adımı
- [x] **Gün 17, Arama:** dense, sparse (Postgres FTS) ve RRF, `POST /workspaces/{wid}/search`
- [x] **Gün 18, Rerank:** `/rerank`, `bge-reranker-v2-m3`, gecikme ölçümü
- [x] **Gün 19, Arama ekranı:** her sonuçta hangi adımdan hangi skorla geldiği
- [x] **Gün 20, İlk küçük veri seti:** 5 belge, 40 soru, sayfa bazlı kanıt. Retrieval ayarları tahminle değil bununla seçilir.
- [x] **Gün 21, Ölçüm:** tek komutla Recall@5 tablosu, embedding modeli karşılaştırması (`bge-m3` ve `Qwen3-Embedding-0.6B`), sparse sıralama karşılaştırması (`ts_rank_cd`, `ts_rank`, BM25), belgeler, `v0.2.0`

**Çıkış:** dense, sparse, hibrit ve hibrit+rerank için Recall@5 tablosu tek komutla üretiliyor.

### M3: Grounded QA (hafta 6-7)
- [x] **Gün 22, LLM sağlayıcıları:** `openai_compatible` (Ollama ile) ve `anthropic` adapter'ları, `FakeLLMProvider`, aynı sözleşme testleri üçüne de kayıtlı cevaplarla; modeller sunucu ayarından, `GET /models`, `POST /models/{id}/health`
- [x] **Gün 23, Cevap:** sürümlü prompt dosyası, context (`[S1]` etiketleri), kaynak doğrulama, "belgede bulunamadı"
- [x] **Gün 24, Chat API:** `conversations` ve `messages` tabloları, `POST /workspaces/{wid}/chat` SSE (`retrieval`, `token`, `citations`, `done`, `error`), konuşma listesi ([ADR 14](adr/0014-chat-stream.md))
- [x] **Gün 25, Chat ekranı:** PDF + chat, kaynağa tıklayınca sayfaya gitme ve alıntıyı vurgulama, hosted model uyarısı
- [x] **Gün 26, Yerel model ve cevap kalitesi:** 6 GB VRAM'e sığan model seçimi (Ollama), context uzunluğu kontrolü, `mini` setinde ilk cevap ve çekimserlik ölçümü. Gün 23 denemesinde görülen zayıf cevaplar için:
  - Teşhis: `ask --show-sources`, modelin gördüğü parçaları gösterir. Ölçümde her soru için iki ayrı sonuç: doğru parça ilk 5'te mi (arama), geldiyse cevap doğru mu (model).
  - Arama tarafı: reranker açık/kapalı ve 5/8 kaynak karşılaştırması.
  - Model tarafı: Llama 3 8B ile Türkçe'de ve biçimde daha iyi aday (ör. Qwen2.5 7B Instruct, 4-bit) karşılaştırması. Claude bir kez üst sınır olarak, yalnızca kullanıcı onayıyla.
  - Prompt `answer-v2`: Türkçe örnek, "ilk cümlede doğrudan cevap", alıntı başlık değil destekleyen tam cümle, alıntılar yalnızca `---` altında. v1 ile aynı sorularda karşılaştırılır.
  - Biçim: Ollama JSON şeması ile yapılandırılmış çıktı denemesi.
  - Zayıf kanıt: en az kelime sayısı, başlık gibi görünen alıntıları ayırma.
  - Doğrulanamayan alıntıda bir kez düzeltme isteği (süreye etkisi ölçülerek).
  - Kural: tek soruya bakarak ayar yapılmaz. Her değişiklik `mini` setinde ölçülür ve sonuç tabloya yazılır.
  - **Sonuç ([ADR 16](adr/0016-answer-settings.md)):** `answer-v2` varsayılan (grounded %47'den %59'a), Llama 3 8B yerel model, 5 kaynak, düzeltme isteği chat'te kapalı (1 soruluk fark). Yanlış numarayla verilen alıntı doğru kaynağa bağlanıyor (`found_in`). Reranker'lı ölçüm ve Claude üst sınırı bekliyor. Ollama JSON şeması denenmedi: biçim hataları artık az, asıl sorun alıntıyı harfi harfine kopyalamak.
- [x] **Gün 27, Multimodal mod:** bulunan sayfaların görüntüsünü vision modele verme, `vision` model ayarı, `mode: pages`, `answer-pages-v1`, bağlam sınırı kontrolü ([ADR 15](adr/0015-pages-as-images.md))
- [x] **Gün 28:** fake LLM ile uçtan uca test (kaynağından alıntı yapan sahte model, chat ekranı), belgeler, `v0.3.0`

**Çıkış:** cevabı belgede olan ve olmayan sorular doğru davranıyor. Provider değişikliği yalnızca konfigürasyonla yapılıyor.

### M4: Benchmark (hafta 8-10)
Ayrıntı Bölüm 10'da.

- [x] **Gün 29, Cevap doğruluğu:** her soruya cevabın olmazsa olmaz parçaları (`answer_keys`), Türkçe ve İngilizce normalizasyon (`I/ı`, `İ/i`, `1.234,56`, "otuz" = 30), deterministik eşleşme, bootstrap güven aralığı ve paired bootstrap, `dataset score` ve `dataset compare`; eski ölçümlerin ham cevaplarından yeniden puanlanması
  - **Sonuç ([ADR 17](adr/0017-answer-correctness.md)):** answer-v1'den v2'ye Correct %78'den %66'ya düştü ve bu fark kesin (paired bootstrap). Grounded'daki artış ise kesin değil. v2, soruya cevap vermek yerine komşu cümleyi kopyalayabiliyor. Supported (doğru ve kanıtlı) Llama'da %34-41, Qwen2.5 7B'de %44. Sıradaki prompt bu hatayı hedeflemeli.
- [x] **Gün 30, Deney runner'ı:** deney YAML'ı, kaldığı yerden devam, ham çıktı + model digest + veri seti hash'i + git SHA, hata oranı ayrı
- [x] **Gün 31, Benchmark tabloları ve API:** `datasets`, `evaluation_cases`, `benchmark_experiments`, `benchmark_runs`, `benchmark_results`; JSONL import, publish, `dry_run` maliyet tahmini, `budget_usd`
  - **Karar ([ADR 18](adr/0018-experiments-in-the-api.md)):** maliyet tavan olarak tahmin edilir, bütçe her sorudan önce kontrol edilir; deney worker'da 45 dakikalık dilimlerle ve kendi kuyruğunda çalışır. 
  - **Sonuç:** Gün 30'daki prompt deneyi API ve worker üzerinden tekrarlandı (mini v2, Llama 3 8B, 80 cevap, 6 dk 47 sn, hata yok, $0). Correct CLI ile aynı (v1 %78, v2 %66), Supported ve Grounded birer soru düşük: sıcaklık 0'da bile cevaplar birebir aynı değil. ADR 17'nin bulgusu geçerli.
- [x] **Gün 32, Kontrol koşulları:** closed-book ve oracle; hata retrieval'da mı modelde mi
  - **Karar ([ADR 19](adr/0019-control-conditions.md)):** run'ın `context` alanı `retrieval`, `oracle` (kanıt sayfaları, bütün hâliyle) veya `closed_book` (kaynaksız, `closed-book-v1` prompt'u); `dataset attribute` her yanlışı arama (sayfa bulunamadı / bulundu ama model şaştı) ya da model olarak ayırıyor.
  - **Sonuç:** Llama 3 8B, mini v2. Oracle ile Grounded %44'ten %78'e, Supported %31'den %69'a çıktı (ikisi de kesin); Correct %78'den %88'e (kesin değil). Arama yüzünden yanlış olan 6 cevabın 5'inde doğru sayfa kaynaklar arasındaydı (gürültü), 1'inde yoktu; 1 cevap modelin hatası. Closed-book'ta Correct %12: sorular ezberi değil okumayı ölçüyor. Sıradaki adım: daha az ya da daha iyi sıralanmış kaynak (reranker).
- [x] **Gün 33, LLM judge:** açık uçlu cevaplar için judge, 50 elle etiketli cevapla kalibrasyon (Cohen's kappa)
  - **Karar ([ADR 20](adr/0020-llm-judge.md)):** `judge-v1` referans cevapla karşılaştırır (`correct`/`partial`/`incorrect`); `dataset labels` 50 cevaplık etiket dosyası çıkarır, `dataset calibrate` kappa'yı aralığıyla verir. Kappa aralığının tamamı 0,6'nın üstünde değilse judge ana metrik olmaz. `judge-v2` sorunun dilini de bilir: Türkçe soruya başka dilde cevap en fazla `partial`. 50 cevap bu kurala göre etiketlendi (34 correct, 9 partial, 7 incorrect): [etiket dosyası](../experiments/labels/mini-v2-llama3.jsonl). **Sonuç:** Qwen 2.5 7B judge'ı insan etiketleriyle yeterince uyuşmuyor. Doğru/değil kappa'sı `judge-v1` için 0,43 (0,15-0,68), `judge-v2` için 0,31 (0,05-0,56). Judge ana metrik olmadı; cevap anahtarları ana metrik olarak kalıyor. `judge-v2` dil kuralını uygulamadı ve başka yerlerde gereksiz sertleşti. Dil kontrolü sonra kodla yapıldı (`language.py`, varsayılan): `judge-v1` ile birlikte kappa 0,70 (0,48-0,88). Daha iyi, ama aralığın alt ucu hâlâ 0,6'nın altında; judge ikinci metrik olarak kalıyor. Kural bu etiket dosyasına bakarak yazıldığı için 0,70 bir geliştirme sonucu sayılır.
- [x] **Gün 34, Veri seti:** 15-20 belge, 150 soru, `dev`/`test` ayrımı, elle doğrulama
  - **Sonuç:** `datasets/bench`: 15 belge (8 Türkçe, 7 İngilizce, 571 sayfa), 160 soru. dev 50 (mini'nin 40 sorusu + yeni belgelerden 10), test 110 (yeni, hiçbir ayar görmedi). 28 cevapsız soru (%17,5). Sorular Claude tarafından taslak olarak yazıldı; her alıntının tek bir sayfada olduğu script ve `dataset check` ile doğrulandı. Elle doğrulama (`draft` → `verified`) bir kişi tarafından yapılmayı bekliyor.
- [x] **Gün 35, Deneyler ekranı:** koşular, karşılaştırma, soru bazında fark
  - **Sonuç:** `/experiments` sayfası çalışma alanındaki deneyleri listeliyor; çalışan deney 5 saniyede bir yenileniyor. Deney sayfası her koşunun metriklerini %95 aralığıyla gösteriyor. İki koşu seçilince her metrik için paired bootstrap farkı, aralığı ve "kaç soruda daha iyi/kötü" sayısı geliyor. Soru listesi seçilen metrikte iki koşunun ayrıldığı soruları gösteriyor; açılan satırda beklenen cevap ve iki cevap yan yana. Yeni uç noktalar: `GET /workspaces/{id}/experiments`, `GET /experiments/{id}/compare?first=&second=`. İkisi de yalıtım testinde.
- [ ] **Gün 36, Deneyler:** E1-E5 ve sonuç raporu
- [ ] **Gün 37:** belgeler, `v0.4.0`

### M5: Yayın (hafta 11)
- OpenTelemetry: upload, worker, retrieval ve LLM adımlarını kapsayan trace
- Rate limiting, kullanıcı başına günlük token ve dosya kotası
- S3 adapter'ı ve signed URL (barındırma gerektiriyorsa)
- Demo: örnek belgeler hazır, yükleme kısıtlı, harcama limiti sabit
- README: sonuç tablosu, kısa video, bilinen sınırlar

**Demo maliyeti:** GPU'suz küçük bir sunucu ve hosted LLM kullan. `bge-m3` ve reranker CPU'da birkaç GB RAM ister; sunucu boyutunu ölçerek seç.

---

## 10. Değerlendirme tasarımı

### Veri seti

| | Hedef |
|---|---|
| Belgeler | 15-20, yarısı Türkçe yarısı İngilizce, yeniden kullanım lisansı açık |
| Sorular | 150: 50 dev, 100 test |
| Tipler | Tek bilgi, sayısal, tablo, çok sayfalı, **cevapsız (yaklaşık %20)** |
| Her soruda | Cevap, cevap formatı, kanıt sayfaları ve alıntı |

- Prompt ve ayarlar yalnızca **dev** üzerinde yapılır. Test bölümü son deneylerde kullanılır.
- LLM ile taslak soru üretilebilir, ama her soru elle doğrulanır ve bu yazılır.
- PDF'ler repoya konmaz; URL, checksum ve indirme scripti konur.
- Dış karşılaştırma için **MMLongBench-Doc** uygundur: 135 belge, 1.082 soru, sayfa bazlı kanıt. Ticari olmayan araştırma lisanslıdır, yeniden dağıtılmaz.

### Metrikler

| Katman | Metrik |
|---|---|
| Retrieval | Sayfa bazlı Recall@k, MRR, nDCG@k |
| Cevap | Sayısal ve kısa cevapta deterministik eşleşme, açık uçluda LLM judge |
| Kaynak | Alıntı doğrulanma oranı, kanıt sayfası precision ve recall |
| Güvenilirlik | Cevapsız soruda doğru çekimserlik, cevaplı soruda gereksiz çekimserlik |
| Sistem | p50/p95 gecikme, ilk token süresi, soru başına maliyet, hata oranı |

Türkçe normalizasyonda `I/ı` ve `İ/i` dönüşümü ile `1.234,56` sayı formatı ayrıca ele alınır. Python'un `lower()` fonksiyonu bunu doğru yapmaz.

### Geçerlilik kuralları

1. **LLM judge kalibre edilir.** En az 50 cevap elle etiketlenir, judge ile uyum (Cohen's kappa) raporlanır. Uyum düşükse judge sonucu ana metrik olmaz. Judge mümkünse ölçülen modellerden farklı bir aileden seçilir.
2. **Belirsizlik yazılır.** 100 soruda %50 civarı bir doğruluğun %95 güven aralığı yaklaşık ±10 puandır. Karşılaştırmalar paired bootstrap ile yapılır, aralık sıfırı içeriyorsa kazanan ilan edilmez.
3. **Kontrol koşulları:** *closed-book* (belge verilmez; model cevabı ezbere mi biliyor) ve *oracle* (doğru sayfalar verilir; hata retrieval'da mı modelde mi).
4. **Hatalar gizlenmez.** Timeout ve API hatası yanlış sayılır, ayrıca hata oranı olarak gösterilir.
5. **Tekrar üretilebilir olan konfigürasyondur, cevap değil.** Hosted modeller aynı girdide farklı cevap verebilir. Ham çıktılar, dönen model kimliği, Ollama model digest'i, prompt sürümü, veri seti hash'i ve git SHA saklanır.
6. **Gecikme adil ölçülür.** Laptop GPU'su ile hosted API'nin gecikmesi model kalitesi gibi sunulmaz, donanım yazılır.

### Planlanan deneyler

| # | Soru | Karşılaştırma |
|---|---|---|
| E1 | Hibrit arama ve rerank işe yarıyor mu? | dense / sparse / hibrit / hibrit+rerank |
| E2 | Pahalı parsing değer mi? | pypdfium2 / Docling, özellikle tablo soruları |
| E3 | Yerel model ne kadar geride? | Küçük yerel model / hosted modeller, normal ve oracle |
| E4 | Görüntü metne üstün mü? | Metin / sayfa görüntüsü |
| E5 | Türkçe ile İngilizce arasında fark var mı? | Tüm deneylerin dile göre kırılımı |

Tüm kombinasyonlar çalıştırılmaz. Önce retrieval ayarı E1 ve E2 ile sabitlenir, modeller onun üzerinde karşılaştırılır. **E5 projeyi en çok farklılaştıran kısımdır.**

Deneyler YAML'dan çalışır, yarıda kalırsa tamamlanmış soruları atlar. Her deneyden önce maliyet tahmini gösterilir, `budget_usd` aşılınca durur.

---

## 11. Kalite ve güvenlik

### Testler

| Tür | Kapsam | Ne zaman |
|---|---|---|
| Unit | Chunker, RRF, metrikler, kaynak doğrulama, maliyet | Her commit |
| Entegrasyon | Repository, API, worker; gerçek PostgreSQL ve Redis | Her PR |
| Sözleşme | Tüm LLM provider'larına aynı testler, kayıtlı cevaplarla | Her PR |
| E2E | Compose ile upload'dan cevaba, fake LLM ile | main'e merge |
| Canlı | Gerçek API'lerle birkaç çağrı | Elle |

Metrik fonksiyonları elle hesaplanmış örneklerle test edilir. Metrikteki hata bütün sonuçları geçersiz kılar.

### Güvenlik

| Risk | Önlem |
|---|---|
| Zararlı veya aşırı büyük PDF | Boyut, sayfa, süre ve render çözünürlüğü limiti; root olmayan container; bellek limiti |
| Workspace sızıntısı | Sorgu içinde filtre, her endpoint için izolasyon testi |
| Belge içinden prompt injection | Belge metni ayrılmış bölümde veri olarak verilir, modele tool verilmez, çıktıdaki HTML render edilmez |
| API anahtarı sızıntısı | Yalnızca ortam değişkeni, loglarda maskeleme, CI'da secret taraması |
| SSRF | `base_url` yalnızca sunucu konfigürasyonundan, kullanıcıdan alınmaz |
| Parola denemesi | argon2, Redis'te deneme sınırı, hesabın var olup olmadığını belli etmeyen tek tip hata |
| Demo maliyeti | Kota, rate limit, sağlayıcıda harcama limiti |
| Gizlilik | Hosted model seçilince belge parçalarının dışarı gittiği arayüzde yazılır; loglara belge metni yazılmaz |

### Riskler

| Risk | Karşılık |
|---|---|
| Veri seti hazırlamak tahminden uzun sürer | M2'de 40 soruyla başla, her hafta ekle. 150 yetişmezse 100 ile yayımla, aralıkları yaz. |
| 6 GB VRAM yetmez | 4B sınıfı quantize model; büyük açık modeller için kısa süreli kiralık GPU + vLLM |
| Docling yavaş veya ağır kalır | Opsiyonel parser, bloklayıcı değil |
| Kapsam büyür | Yeni fikir issue olur, sürmekte olan milestone'a girmez |

### "Bitti" tanımı

Test yazıldı, CI yeşil, migration varsa iki yönde çalışıyor, yeni endpoint'in yetki testi var, README veya ADR güncel.

---

## 12. Kaynaklar

- İsim çakışması: [DOCBENCH, arXiv 2407.10701](https://arxiv.org/pdf/2407.10701)
- PDF lisansı: [PyMuPDF dokümantasyonu](https://pymupdf.readthedocs.io/en/latest/about.html)
- MinIO: [GitHub deposu](https://github.com/minio/minio), [InfoQ](https://infoq.com/news/2025/12/minio-s3-api-alternatives/)
- Celery: [FAQ](https://docs.celeryq.dev/en/main/faq.html), [Redis broker](https://docs.celeryq.dev/en/v5.6.0/_sources/getting-started/backends-and-brokers/redis.rst.txt)
- pgvector: [0.8.0 duyurusu](https://www.postgresql.org/about/news/pgvector-0.8.0-released-2952/)
- Türkçe embedding: [Mecellem, arXiv 2601.16018](https://arxiv.org/pdf/2601.16018)
- Veri seti: [MMLongBench-Doc](https://github.com/mayubo2333/MMLongBench-Doc)

Model lisansları (14 Aralık 2026): `bge-m3` MIT, `bge-reranker-v2-m3` Apache-2.0.

Eklemeden önce kontrol edilecekler: pypdfium2 lisans dosyası, SeaweedFS'in güncel durumu.
