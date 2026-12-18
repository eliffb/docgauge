# Öğrenme notları

DocGauge'u geliştirirken karşılaştığım teknik kavramlar. Her not bir geliştirme gününe karşılık gelir ve kavramı projedeki gerçek kodla anlatır.

| Not | Konular |
|---|---|
| [Gün 1: Temel](gun-01-temel.md) | API, FastAPI, Docker, Compose, ortam değişkenleri, health check, test, CI |
| [Gün 2: Veritabanı ve yetki](gun-02-veritabani-ve-yetki.md) | ORM, migration, kısıt, indeks, transaction, JWT, yetkilendirme, izolasyon |
| [Gün 3: Dosya yükleme](gun-03-dosya-yukleme.md) | Streaming, middleware, path traversal, adapter, atomik yazma, problem+json, cursor |
| [Gün 4: PDF işleme](gun-04-pdf-isleme.md) | PDF yapısı, parser, generator, Unicode, kalıcı ve geçici hata, process, hash |
| [Gün 5: Worker ve dayanıklılık](gun-05-worker-ve-dayaniklilik.md) | Kuyruk, Celery, lease, fencing token, idempotency, backoff, yapılandırılmış log |
| [Gün 6: Dayanıklılık testleri](gun-06-dayaniklilik-testleri.md) | Yetki testi, mutation testing, HTTP Range, 409, connection pool, hata enjeksiyonu, TCP ve kilitler |
| [Gün 7: Uçtan uca test ve belgeler](gun-07-uctan-uca-test-ve-belgeler.md) | Test piramidi, e2e, flaky test, Compose override, CI, ADR, README |
| [Gün 8: OCR](gun-08-ocr.md) | Tesseract, DPI, eşik seçimi, subprocess, timeout, decompression bomb, fake, ölçerek ayarlama |
| [Gün 9: Giriş](gun-09-giris.md) | Hash ve şifreleme farkı, salt, argon2, timing attack, rate limiting, race condition, fail open |
| [Gün 10: Arayüzün temeli](gun-10-arayuz-temeli.md) | React, Next.js, server ve client component, httpOnly cookie, BFF, XSS, CSRF, OpenAPI tipleri |
| [Gün 11: Belge listesi](gun-11-belge-listesi.md) | Server state, TanStack Query, polling, yükleme ilerlemesi, erişilebilirlik |
| [Gün 12: Belge görüntüleme](gun-12-belge-goruntuleme.md) | pdf.js, Web Worker, WebAssembly, code splitting, adreste durum |
| [Gün 13: Docling](gun-13-docling.md) | Tablo çıkarma, strategy pattern, bağımlılık çakışması, imaj küçültme, graceful degradation |
| [Gün 14: Tarayıcı testleri](gun-14-tarayici-testleri.md) | Playwright, test verisi, CI işleri, SemVer |
| [Gün 15: Chunking](gun-15-chunking.md) | RAG, retrieval, chunk, token, tokenizer, örtüşme, regex, invariant, upsert |
| [Gün 16: Embedding](gun-16-embedding.md) | Vektör, cosine, bge-m3, pgvector, servis ayırma, batch, quantization, Docker volume, retry |
| [Gün 17: Hibrit arama](gun-17-hibrit-arama.md) | Dense, sparse, full-text search, stemming, stop word, IDF, BM25, RRF, MRR, Türkçe I/ı |
| [Gün 18: Reranker](gun-18-reranker.md) | Bi-encoder, cross-encoder, iki aşamalı arama, GPU, CUDA, VRAM, float16, feature flag |
| [Gün 19: Arama ekranı](gun-19-arama-ekrani.md) | Açıklanabilirlik, karşılaştırılamayan puanlar, capability discovery, özel veriler ve adres, staleTime |
| [Gün 20: Veri seti](gun-20-veri-seti.md) | Ground truth, lisans, SHA-256, tekrar üretilebilirlik, sayfa + alıntı kanıtı, çekimserlik, dev/test, overfitting |
| [Gün 21: Ölçüm](gun-21-olcum.md) | Recall@k, MRR, ts_rank ve ts_rank_cd, BM25 ve IDF, asimetrik embedding, ayar başına indeks, belirlenimcilik, küçük örneklem |
| [Gün 22: LLM sağlayıcıları](gun-22-llm-saglayicilari.md) | Adapter, Protocol, async, streaming, SSE, token, finish reason, TTFT, retry, SSRF, sözleşme testi, kayıtlı cevap |
| [Gün 23: Cevap ve kaynak doğrulama](gun-23-cevap-ve-kaynak.md) | Grounding, halüsinasyon, prompt, sürümlü prompt, context, prompt injection, alıntı doğrulama, normalizasyon, çekimserlik |
| [Gün 24: Chat API](gun-24-chat-api.md) | SSE, polling ve WebSocket, async generator, iptal ve shield, discriminated union, akış filtresi, property-based test, JSONB, clock_timestamp, stateless chat, query rewriting |
| [Gün 25: Chat ekranı](gun-25-chat-ekrani.md) | ReadableStream, TextDecoder, AbortController, sıkıştırma ve tamponlama, önbelleği akışla doldurmak, PDF metin katmanı, escape ve defense in depth, privacy by default, React key, node:test, trade-off: cevap ve kaynaklar birlikte |
| [Gün 26: Cevap kalitesi](gun-26-cevap-kalitesi.md) | Arama ve modeli ayrı ölçmek, grounded, çekimserlik, prompt sürümleri, zayıf kanıt, yanlış etiket, düzeltme isteği, context window, gürültü ve küçük örneklem |
| [Gün 27: Multimodal mod](gun-27-multimodal.md) | Vision model, resim token'ları, rendering, JPEG, context window ve sessiz kesme, Modelfile, resim kanıt değil, yetenek kontrolü sunucuda |
| [Gün 28: Sahte modelle e2e ve v0.3.0](gun-28-surum-0-3.md) | e2e test, test double, belirlenimcilik, ayarla değişen provider, rol ve erişilebilir isim, test piramidi, SemVer, git tag |
| [Gün 29: Cevap doğruluğu](gun-29-cevap-dogrulugu.md) | Cevap anahtarı, kök eşleştirme, Türkçe normalizasyon (I/ı, NFKD, sayı biçimi, yazıyla sayı), Correct ve Supported, bootstrap güven aralığı, paired bootstrap, metrik seçimi |
| [Gün 30: Deney runner'ı](gun-30-deney-runner.md) | YAML ve `safe_load`, bildirimsel deney, JSONL, checkpoint ve resume, meta ve digest, survivorship bias, hata oranı, yeniden üretilebilirlik |
| [Gün 31: Benchmark tabloları ve API](gun-31-benchmark-api.md) | JSONB ve sütun dengesi, CHECK kısıtı, RESTRICT, değişmezlik ve sürüm, kanonik hash, atomik import, tavan maliyet, `Decimal`, `dry_run`, bütçe, fail-safe, time slicing, advisory lock, sweep, koşullu UPDATE |
| [Gün 32: Kontrol koşulları](gun-32-kontrol-kosullari.md) | Kontrol koşulu, oracle, closed-book, hata atfı ve ablation, üst sınır, benchmark contamination, geriye uyumluluk |
| [Gün 33: LLM judge ve kalibrasyon](gun-33-llm-judge.md) | LLM-as-a-judge, referans cevap, gerekçe önce, self-preference, ground truth, anchoring, Cohen's kappa, Landis ve Koch, aralığın alt ucu, ölçüm aracını ölçmek |
| [Gün 34: Benchmark veri seti](gun-34-veri-seti.md) | dev/test ayrımı, benchmark'a aşırı uyum, soru tipleri, doğru çekimserlik, sayfa + alıntı kanıtı, tekil alıntı, otomatik kontrolün sınırı, checksum |
| [Gün 35: Deneyler ekranı](gun-35-deneyler-ekrani.md) | Tek kaynakta hesap, sayıyı aralığıyla göstermek, paired karşılaştırma, ayrışan sorular, hata analizi, polling, şemadan türeyen yalıtım testi |

**Nasıl çalışmalı:** notu oku, bağlantı verilen kodu aç, sondaki soruları nota bakmadan cevapla. Cevaplayamadığın soru tekrar edeceğin konudur.
