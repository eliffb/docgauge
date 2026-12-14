# Gün 5: Worker ve dayanıklılık

**Ne kurduk?** Yüklenen belgeyi arka planda işleyen ve çökse bile işi kaybetmeyen bir sistem. Projenin şimdiye kadarki en önemli mühendislik kısmı burası.

```
API ──(iş kaydı)──> PostgreSQL <──(işi al, sonucu yaz)── Worker
 └──(job_id)──> Redis kuyruğu ──(job_id)────────────────────^
                     ^
Beat ──(30 sn'de bir "takılan var mı?")
```

## 1. Parçalar

- **Kuyruk (queue):** Yapılacak işlerin sırası. API ekler, worker alır. Biri yavaşlasa da diğeri beklemez.
- **Broker:** Kuyruğu tutan sistem. Bizde Redis.
- **Celery:** Python'da arka plan işlerini yöneten kütüphane.
- **Worker:** Kuyruktan iş alıp yapan process.
- **Beat:** Celery'nin saati, belirli aralıklarla görev gönderir. Yalnızca **bir tane** çalışmalıdır.

Kod: [workers/](../../backend/app/workers/)

## 2. Asıl fikir: doğru bilgi tek yerde durur

Redis'teki mesaj kaybolabilir veya iki kez gelebilir. Bu yüzden iş bilgisini Redis'e emanet etmeyiz. İşin gerçek durumu **PostgreSQL'deki satırdır** (source of truth). Mesaj yalnızca "şu işe bir bak" demektir.

- Mesaj kaybolursa: satır hâlâ `queued`, sistem bulup yeniden gönderir.
- Mesaj iki kez gelirse: ikinci worker satırın alınmış olduğunu görür ve bırakır.

**Dual write problemi:** PostgreSQL'e ve Redis'e tek transaction'da yazılamaz. Biz önce PostgreSQL'e yazıp commit ederiz, sonra Redis'e haber veririz. Redis kapalıysa bile yükleme başarılıdır. Bunu Redis'i gerçekten kapatarak denedik.

Bu yaklaşım **transactional outbox** desenine benzer.

## 3. İş durumları (state machine)

```
queued ──al──> running ──bitti──> succeeded
  ^               ├──kalıcı hata──> failed
  └──geçici hata veya worker öldü──┘
```

Durumlar arasında yalnızca tanımlı geçişler yapılabilir.

Kod: [jobs.py](../../backend/app/db/repositories/jobs.py)

## 4. İşi güvenle almak (atomic claim)

```sql
UPDATE processing_jobs SET status = 'running', attempts = attempts + 1, ...
WHERE id = :id AND status = 'queued' RETURNING ...
```

İki worker aynı anda denerse PostgreSQL satırı kilitler: ilki alır, ikincisi bekler, sonra `status` artık `queued` olmadığı için boş döner. "Önce oku, sonra yaz" yapsaydık ikisi de alabilirdi.

## 5. Lease: süreli sahiplik

Worker işi alıp çökerse, satır sonsuza dek `running` mi kalır? Hayır. Worker işi 2 dakikalığına **kiralar** ve çalıştıkça süreyi uzatır. Süre dolduysa worker ölmüş sayılır.

**Sweeper** (süpürücü) 30 saniyede bir bu işleri bulur ve yeniden kuyruğa koyar.

## 6. Fencing token: hortlayan worker

En sinsi senaryo:

1. Worker A işi alır (deneme 1), sonra donar.
2. Lease dolar, iş Worker B'ye geçer (deneme 2) ve biter.
3. A uyanır ve **eski** sonucunu yazmaya çalışır.

Çözüm: her yazma `WHERE attempts = benim_denemem` koşulu taşır. A'nın numarası 1, satırdaki 2 olduğu için yazamaz. Bu numaraya **fencing token** denir.

Testi: `test_slow_worker_cannot_overwrite_the_newer_result`, [test_processing.py](../../backend/tests/integration/test_processing.py)

## 7. At-least-once ve idempotency

Dağıtık sistemlerde "tam olarak bir kez çalışır" garantisi vermek çok zordur. Pratik yol: **en az bir kez** çalıştır, ama tekrar çalışması zarar vermesin.

Bizde sayfalar tek transaction'da silinip yeniden yazılır ve iş durumu da aynı transaction'da değişir. İş on kez çalışsa da sonuç tek kopyadır.

## 8. Retry ve exponential backoff

Geçici hatada hemen tekrar denemek, zaten zorlanan sistemi daha da zorlar. Bekleme süresi her seferinde ikiye katlanır: 30 sn, 60 sn. 3 denemeden sonra `failed` olur.

Deneme sınırı bir şeyi daha çözer: worker'ı her seferinde çökerten **poison message** sonsuz döngüye giremez.

## 9. Celery ayarları

| Ayar | Anlamı |
|---|---|
| `task_acks_late` | Mesaj, iş **bitince** onaylanır |
| `worker_prefetch_multiplier=1` | Worker önden çok mesaj biriktirmez |
| `task_time_limit` | 15 dakikayı aşan iş öldürülür |
| `visibility_timeout` | Onaylanmayan mesaj bu süreden sonra yeniden verilir; iş sınırından uzun olmalı |

## 10. Yapılandırılmış log

`"iş bitti"` yerine JSON:

```json
{"event": "job_succeeded", "job_id": "c510...", "attempt": 2, "pages": 1, "duration_ms": 25}
```

Binlerce satırda `job_id` ile filtreleyip tek işin hikâyesini çıkarabilirsin. `bound_contextvars` sayesinde kimlikler her satıra kendiliğinden eklenir. Belge metnini loglara **yazmayız**, gizli olabilir.

## 11. Katman kuralı

`modules/` içindeki iş mantığı FastAPI'yi de Celery'yi de bilmez. Bu sayede parser ve processor'ı kuyruk olmadan test ettik. Kuralı `import-linter` CI'da denetler, yanlış bir import hata verir.

Yükleme servisi kuyruğu doğrudan çağırmaz, ona `dispatch` fonksiyonu dışarıdan verilir. Testte yerine listeye ekleyen bir fonksiyon koyarız. Buna **dependency inversion** denir.

## Bunu gerçekten denedik

Çalışan worker'ı iş ortasında `docker kill` ile öldürdük. Gerçek log:

```
job_started    attempt=1        ← sonra öldürüldü
sweep_finished requeued=1       ← sweeper fark etti
job_started    attempt=2
job_succeeded  attempt=2        ← tek kayıt, çift sayfa yok
```

## Kendini sına

1. Redis'teki bütün mesajlar silinse ne olur?
2. Lease varken fencing token'a neden ayrıca ihtiyaç var?
3. Kuyruğa haber vermeyi neden commit'ten **sonra** yapıyoruz?
4. `visibility_timeout` iş süresinden kısa olsaydı ne olurdu? Bizim sistem buna nasıl dayanırdı?
5. Sayfaları ve iş durumunu iki ayrı transaction'da yazsaydık hangi hata oluşabilirdi?

## Mülakat cümlesi

> "Kuyruğu doğruluk kaynağı olarak kullanmadım. İş durumu PostgreSQL'de; worker'lar süreli lease ile iş alıyor, deneme numarası fencing token görevi görüyor. Worker'ı iş ortasında öldürerek ve Redis'i kapatarak test ettim: iş kaybolmadı, çift kayıt oluşmadı."
