# Gün 21: Ölçüm

**Ne kurduk?** Tek komutla bütün arama ayarlarını 32 soruda deneyen ve sonucu tablo olarak yazan bir ölçüm. Bununla üç karar verdik: hangi embedding modeli, kelime aramasında hangi sıralama, reranker varsayılan mı?

Kod: [metrics.py](../../backend/app/modules/evaluation/metrics.py), [retrieval.py](../../backend/app/modules/evaluation/retrieval.py), [dataset_cli.py](../../backend/app/dataset_cli.py), BM25: [search.py](../../backend/app/db/repositories/search.py). Karar: [ADR 11](../adr/0011-retrieval-settings.md). Raporlar: [experiments/results](../../experiments/results/).

## 1. Recall@k

"Doğru sayfa ilk k sonuçta var mı?" sorusunun cevabı. 32 sorunun kaçında "evet" ise yüzdesi Recall@k'dır.

- **Recall@1:** ilk sonuç doğru mu?
- **Recall@5:** doğru sayfa ilk 5'te mi? M3'te dil modeline 5 parça vereceğiz. Doğru sayfa bu 5'te yoksa model doğru cevabı veremez. Bu yüzden en önemli sayı bu.

**Sayfa düzeyinde ölçüm:** Bir parça (chunk) birden fazla sayfayı kapsayabilir (`page_start..page_end`). Kapsadığı sayfalardan biri kanıt sayfasıysa isabet sayılır. Gün 20'de anlattığımız gibi, parçalar ayara göre değişir ama sayfalar değişmez; farklı ayarlar böylece karşılaştırılabilir.

**Çok sayfalı sorular (`multi_page`):** Cevabın yarısı 3. sayfada, yarısı 7. sayfadaysa, ilk 5'te yalnızca 3. sayfa varsa soru 0,5 puan alır. Bu yüzden Recall@1 bu sorularda 100 olamaz (tek parça iki sayfayı birden kapsamıyorsa).

**Cevapsız sorular** hesaba girmiyor: bulunacak sayfa yok. Onları M3'te, modelin "bilmiyorum" deyip demediğiyle ölçeceğiz.

## 2. MRR

**Mean Reciprocal Rank:** ilk isabetin sırasının tersi, sorular üzerinden ortalaması.

| İlk doğru sonuç | Puan |
|---|---:|
| 1. sırada | 1 |
| 2. sırada | 0,5 |
| 3. sırada | 0,333 |
| ilk 10'da yok | 0 |

Recall@5 "bulundu mu?" der, MRR "ne kadar yukarıda?" der. İki ayar da Recall@5'te 100 alabilir ama biri doğru sayfayı hep 1. sıraya, öteki hep 4. sıraya koyuyorsa MRR farkı gösterir.

## 3. Sonuçlar

| Arama (bge-m3) | Recall@1 | Recall@5 | MRR@10 | Medyan ms |
|---|---:|---:|---:|---:|
| dense | 65,6 | 92,2 | 0,771 | 35 |
| sparse, `ts_rank_cd` | 42,2 | 78,1 | 0,631 | 10 |
| sparse, `ts_rank` | 57,8 | 85,9 | 0,728 | 8 |
| sparse, BM25 | 57,8 | 90,6 | 0,748 | 113 |
| hibrit, `ts_rank_cd` | 60,9 | 98,4 | 0,781 | 57 |
| hibrit, `ts_rank` | 68,8 | 96,9 | 0,806 | 40 |
| hibrit, BM25 | 65,6 | 96,9 | 0,782 | 173 |
| hibrit, `ts_rank` + rerank | **87,5** | **100** | **0,943** | 428 |

Nasıl okunur?

- **Hibrit, ikisinden de iyi.** Dense bazı soruları kaçırıyor, sparse başkalarını. Birleşince ilk 5'te neredeyse hepsi var. Gün 17'de RRF'i bunun için kurmuştuk.
- **Reranker en büyük kazanç.** Doğru sayfa 32 sorunun 29'unda ilk sırada (onsuz 23). Bedeli: 40 ms yerine 428 ms, ve GPU.
- **Dil karışık sorular** (Türkçe belgeye İngilizce soru, ya da tersi): `ts_rank` ile sparse 5'te 1'ini buluyor; aynı kelime iki dilde aynı yazılmaz. Dense 4'ünü, hibrit 5'ini buluyor.

## 4. `ts_rank_cd` ile `ts_rank` farkı

İkisi de PostgreSQL'in kelime aramasında sonuçları sıralar. Farkları neyi ödüllendirdikleri:

- **`ts_rank`:** sorunun kelimeleri parçada **ne sıklıkla** geçiyor?
- **`ts_rank_cd`** (cover density): sorunun kelimeleri parçada **birbirine ne kadar yakın** duruyor?

"Kurul kaç üyeden oluşur?" sorusunun cevabı "Kurul, dokuz üyeden oluşur" olabilir ama çoğu zaman kelimeler cümlelere dağılmıştır. `ts_rank_cd` yakınlık aradığı için bu parçalara düşük puan verdi. `ts_rank` tek başına 20 soruda doğru sayfayı ilk sıraya koydu, `ts_rank_cd` 15'inde.

Değişiklik ucuz: saklanan veri aynı (`search_vector`), yalnızca sıralama fonksiyonu değişti. Hiçbir belgenin yeniden işlenmesi gerekmedi.

## 5. BM25 ve IDF

Gün 17'de BM25'i anlatmıştık; bugün SQL ile yazıp ölçtük. İki fikir:

1. **IDF (inverse document frequency):** Nadir kelime daha değerlidir. "Kanun" her parçada geçer, hiçbir şey söylemez. "Kesim harcı" az parçada geçer, bulduğu parça büyük ihtimalle doğrudur. Formül: `ln(1 + (N − df + 0,5) / (df + 0,5))`. `N` parça sayısı, `df` kelimenin geçtiği parça sayısı.
2. **Doygunluk:** Bir kelime 10 kez geçiyorsa 10 kat değerli değildir. `k1 = 1,2` ne kadar çabuk doyduğunu, `b = 0,75` uzun parçaların ne kadar cezalandırılacağını belirler.

PostgreSQL'in kendi sıralamalarında IDF yok. Bu yüzden BM25 tek başına en iyi kelime araması oldu. Ama hibritte `ts_rank`'ten iyi değil, ve 3 kat yavaş: her sorguda kapsamdaki bütün parçaların bütün kelimelerini açıp sayıyor. Büyük bir çalışma alanında fark daha da büyür. Karar: değerlendirme seçeneği olarak kalsın, varsayılan olmasın.

**Ders:** "BM25 standarttır, en iyisi odur" bir tahmindi. Ölçünce tek başına iyi, birleşimde fark yaratmıyor çıktı.

## 6. Qwen3-Embedding ve sorgu talimatı

Bazı embedding modelleri soruyu ve belgeyi **farklı** vektörlere çevirir. Buna **asimetrik embedding** denir. Soru kısa ve soru kipinde, belge uzun ve bilgi veren bir metindir. Qwen3-Embedding, sorunun önüne bir talimat (prompt) ekler: "Instruct: Given a web search query, retrieve relevant passages... Query: ...". Belgeye eklemez.

Bu yüzden inference API'sini değiştirdik: `/embed` artık `kind` alıyor (`query` veya `document`). Arama soruyu `query` olarak gönderiyor. Modelin böyle bir talimatı yoksa (bge-m3 gibi) `kind` yok sayılır.

Kontrol: aynı cümle Qwen ile bir kez soru, bir kez belge olarak çevrilince benzerlik 0,84 çıktı. Yani talimat gerçekten uygulanıyor; 1,0 çıksaydı uygulanmıyor demekti.

Sonuç: Qwen hiçbir ölçüde bge-m3'ten iyi değildi (dense Recall@5 87,5'e 92,2; dil karışık sorularda 3'e 4). Fark 2-3 soru: "bge-m3'te kalalım" için yeter, "Qwen kötü" demek için yetmez.

## 7. Ayar başına indeks

Qwen'i denemek için 5 belgenin hepsini yeni modelle yeniden işledik. Sonra bge-m3'e dönünce **hiçbir şeyi yeniden işlemedik**: ölçüm 36 saniyede bitti.

Neden? Gün 15'te her indeksi ayarlarının parmak izine (`config_hash`) bağlamıştık. Model değişince parmak izi değişir, yeni indeks eskisinin **yanına** yazılır, üstüne değil. Eski ayara dönünce eski indeks hâlâ orada. Deney yapmayı ucuzlatan tasarım kararı buydu.

## 8. Ölçümün güvenilirliği

- **Belirlenimci (deterministic):** Aynı ölçümü iki kez çalıştırdık, sayılar birebir aynı çıktı. Bu olmasaydı farkların ne kadarının rastlantı olduğunu bilemezdik.
- **Küçük örneklem:** 32 soruda bir soru 3,1 puan. "68,8'e 65,6" farkı tek sorudur. Bu yüzden ADR'de yalnızca iki sonucu "açık" diye yazdık: reranker kazancı ve `ts_rank_cd`'nin sonuncu olması. Gerisi eğilim.
- **dev setinde ayar:** Ayarları bu 32 soruya bakarak seçtik, yani bu sete uyum sağladık (Gün 20, overfitting). Bu sayılar yayımlanacak sonuç değil. M4'te `test` bölümü ve güven aralıkları gelecek.
- **Sorular hâlâ `draft`:** İnsan gözünden geçmemiş bir soru yanlışsa, ölçüm de o kadar yanlıştır.

## 9. Rapor neler yazıyor?

Her ölçüm iki dosya üretir: okumak için `.md`, programla karşılaştırmak için `.json`. JSON'da sonuç kadar **sonucu neyin ürettiği** de var:

- veri setinin adı, sürümü ve `questions.jsonl` dosyasının SHA-256'sı,
- kodun git commit'i (bu raporlarda `be096e6-dirty`: commit edilmemiş değişikliklerle ölçüldü),
- ayar parmak izi, modeller ve revizyonları, cihaz (`cuda`).

Altı ay sonra "bu 96,9 nereden çıktı?" diye sorulursa cevap dosyada.

**Gecikme:** Süreler RTX 3060 Laptop GPU'da. CPU'da embedding daha yavaş, reranker hiç yok (Gün 18). Medyan kullandık, ortalama değil: tek bir yavaş sorgu (ilk sorguda model ısınması gibi) ortalamayı bozar, medyanı bozmaz.

## Kendin dene

Çalışan stack'i güncelle (API, worker, inference ve web değişti; belge yeniden işlemek gerekmez):

```powershell
docker compose up --build -d
```

Ölçümü çalıştır (e-posta, giriş yaptığın kullanıcının adresi; belgeler o kullanıcının yeni bir çalışma alanına yüklenir):

```powershell
docker compose run --rm -v ./datasets:/datasets -v ./experiments:/experiments api python -m app.cli dataset evaluate /datasets/mini --owner <e-posta>
```

Sonra:

1. `experiments/results/` altındaki yeni `.md` dosyasını aç. Sayılar ADR 11'dekilerle aynı mı? (CPU'daysan rerank satırı olmaz, süreler uzar.)
2. Arama ekranında "Evaluation: mini v1" çalışma alanını seç. Reranker kutusu açıkken ve kapalıyken "Kurul kaç üyeden oluşur?" diye ara. Sıralama nasıl değişiyor?
3. JSON raporunda `csf-03` sorusunu bul. Rerank ile bile ilk sırada değil. Neden olabilir? Sorunun kanıt sayfasına bak.

## Sorular

1. Recall@5 ile MRR neyi ayrı ayrı ölçer? Hangisi M3 için daha önemli, neden?
2. İki sayfalı bir sorunun ilk 5'te yalnızca bir sayfası varsa Recall@5 kaç olur?
3. `ts_rank_cd` neden `ts_rank`'ten kötü çıktı?
4. IDF nedir? PostgreSQL'in kendi sıralamalarında neden eksikliği hissedildi?
5. BM25 tek başına en iyiyken neden varsayılan yapmadık?
6. Asimetrik embedding nedir? Qwen için API'ye neden `kind` ekledik?
7. bge-m3'e dönünce neden hiçbir belgeyi yeniden işlemedik?
8. 32 soruda 3 puanlık bir farka neden karar bağlamıyoruz?
9. Bu sayıları neden "sistemin başarısı" diye yayımlayamayız?
