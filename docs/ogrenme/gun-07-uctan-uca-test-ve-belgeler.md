# Gün 7: Uçtan uca test ve belgeler

**Ne kurduk?** Bütün sistemi gerçek container'larla ayağa kaldırıp dışarıdan sınayan testleri, bunların CI'da çalışmasını, README'yi ve ilk mimari karar kayıtlarını. Sprint 1 burada bitiyor.

## 1. Test piramidi

| Tür | Neyi sınar | Bizde | Süre |
|---|---|---|---|
| **Unit** | Tek parça, dış servis yok | `tests/unit` | Milisaniyeler |
| **Integration** | Kod + gerçek PostgreSQL | `tests/integration` | Birkaç saniye |
| **End-to-end (e2e)** | Bütün sistem, kullanıcı gibi HTTP ile | `e2e/` | Yaklaşık 1 dakika |

Yukarı çıktıkça test gerçeğe yaklaşır ama yavaşlar ve hatanın yerini bulmak zorlaşır. Bu yüzden altta çok, üstte az test olur. Bizde 63'e 5.

E2e'nin yakaladığı, diğerlerinin yakalayamadığı hatalar: yanlış Docker ayarı, eksik ortam değişkeni, API ile worker'ın farklı klasöre bakması.

## 2. Flaky test

Kod değişmediği halde bazen geçen, bazen kalan teste **flaky** denir. Zararı büyüktür: insanlar kırmızı sonucu ciddiye almamaya başlar.

| Neden | Bizim çözümümüz |
|---|---|
| Sabit süre beklemek | `wait_until`: koşul sağlanana kadar yokla, süre dolarsa hata ver |
| Önceki çalıştırmadan kalan veri | Her PDF'te rastgele kimlik |
| Bir testin diğerini bozması | Her testten sonra servisler yeniden başlatılır |

**Gerçek örnek:** ilk denemede "tekrarlanan mesaj" testi hata verdi, sistem ise doğru çalışmıştı. Test, Redis'te onaylanmamış hiç mesaj kalmamasını bekliyordu. Oysa önceki testte öldürdüğümüz worker'ın mesajı orada duruyordu ve 30 dakika duracaktı (`visibility_timeout`). Test yalnızca kendi işine bakacak şekilde düzeltildi. Ders: test hata verince önce **kimin** yanıldığını kanıtla.

## 3. Compose override ve proje izolasyonu

E2e testleri container öldürüyor. Geliştirme verine dokunmaması için ayrı bir Compose **projesi** kullanıyoruz:

```
docker-compose.yml  +  docker-compose.e2e.yml  =  docgauge-e2e projesi
```

İkinci dosya yalnızca farkları yazar: başka port (18000), ayrı volume, kısa lease. Container ve volume adları proje adıyla başladığı için karışmazlar. `!reset` ve `!override`, listeleri birleştirmek yerine siler veya değiştirir.

Kod: [docker-compose.e2e.yml](../../docker-compose.e2e.yml)

## 4. CI'da iki iş

- `backend`: biçim, lint, tip, katman kuralı, unit ve integration testleri
- `e2e`: image'ı build eder, sistemi kurar, worker'ı öldürür

İkisi **paralel** çalışır. CI makinesi her seferinde boştur, yani her push'ta "temiz bir bilgisayarda kurulabiliyor mu?" sorusu da cevaplanır. Hata olursa container logları yazdırılır; CI makinesine sonradan bağlanıp bakamazsın.

Kod: [ci.yml](../../.github/workflows/ci.yml)

## 5. ADR: kararın nedenini yazmak

**ADR** (Architecture Decision Record), bir mimari kararın kısa kaydıdır: bağlam, karar, alternatifler, sonuçlar. Kod **ne** yaptığını gösterir, **neden** öyle olduğunu ve neyin elendiğini göstermez.

İyi bir ADR kararın bedelini de yazar. Dezavantajı olmayan karar yoktur; yazılmamışsa düşünülmemiş demektir. Karar değişirse eski ADR silinmez, "yerini ADR 7 aldı" diye işaretlenir.

Kod: [docs/adr/](../adr/)

Mülakatta "neden mikroservis yapmadın?" sorusunun cevabı [ADR 1](../adr/0001-modular-monolith.md)'dir.

## 6. README kimin için?

CV projesinde README'yi çoğu kişi bir dakikadan az inceler. Sıra buna göre: ne işe yarar, **bugün** ne çalışıyor, mimari şema, nasıl çalıştırılır. Henüz yapılmamış özellikleri yapılmış gibi yazmak mülakatta geri döner, bu yüzden planlananlar ayrı belirtildi.

Şema **Mermaid** ile yazıldı: metinden çizilir, GitHub gösterir, git'te farkı okunur.

## Kendini sına

1. Neden bütün testleri e2e yazmıyoruz?
2. `wait_until`, `sleep(30)`'dan hangi iki açıdan iyi?
3. E2e testleri geliştirme projesiyle aynı Compose projesini kullansaydı ne olurdu?
4. Birine "neden Celery'ye güvenmeyip PostgreSQL'de iş satırı tuttun?" sorusunu ADR 2'ye bakmadan anlat.
5. Kararın dezavantajını yazmak neden güven verir?

## Mülakat cümlesi

> "CI her push'ta bütün sistemi sıfırdan kuruyor, 100 sayfalık bir PDF işlenirken worker'ı SIGKILL ile öldürüyor ve sonunda tam 100 sayfa olduğunu kontrol ediyor."
