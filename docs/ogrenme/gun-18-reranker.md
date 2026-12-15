# Gün 18: Reranker

**Ne kurduk?** Aramanın bulduğu en iyi 30 parçayı soruyla birlikte yeniden okuyup sıralayan ikinci bir model. Ekran kartı gerektiriyor ve yalnızca istenince çalışıyor.

## 1. Bi-encoder ve cross-encoder

| | **Bi-encoder** (embedding) | **Cross-encoder** (reranker) |
|---|---|---|
| Okuma şekli | Soru ve metin ayrı ayrı | Soru ve metin **birlikte** |
| Ne üretir? | Vektör | 0 ile 1 arası uygunluk puanı |
| Önceden hesaplanır mı? | Evet, belge yüklenirken | Hayır, her soruda baştan |
| Hız | Çok hızlı | Yavaş |

Benzetme: Bi-encoder kitapların arka kapağını okuyup raflara dizen kişi. Cross-encoder sorunu dinleyip sayfaları tek tek okuyan kişi. İkincisi daha isabetli olabilir ama bütün kütüphaneyi okuyamaz.

## 2. İki aşamalı arama

```
71 parça ──hızlı arama──> 30 aday ──reranker──> en iyi 10
```

İlk aşamanın işi doğru parçayı **kaçırmamak** (recall), ikincinin işi onu **üste taşımak** (precision). İlk aşama kaçırırsa reranker onu kurtaramaz, çünkü hiç görmez.

Kod: [service.py](../../backend/app/modules/retrieval/service.py)

## 3. Önce ölçtük, sonra tasarladık

Kod yazmadan önce deneme betiğiyle ölçtük:

| 30 aday | Süre |
|---|---|
| İşlemci (i7-11800H) | 21,6 sn |
| Ekran kartı (RTX 3060) | 0,56 sn |

Hiç kimse arama için 22 saniye beklemez. Bunu baştan öğrendiğimiz için tasarım değişti: reranker varsayılan olarak kapalı, GPU ayar dosyasıyla açılıyor. Önce her şeyi yazıp sonra ölçseydik işin bir kısmını çöpe atardık.

Riskli varsayımı küçük ve atılabilir bir kodla sınamaya **spike** denir.

## 4. GPU neden bu kadar hızlı?

Sinir ağları dev matris çarpımlarıdır. CPU'nun az sayıda güçlü çekirdeği vardır; GPU'nun aynı işlemi paralel yapan binlerce küçük çekirdeği.

Bu yüzden Gün 16'daki sonuç tersine dönüyor: **batch** CPU'da zararlıydı, GPU'da gerekli. Kodda cihaza göre seçiliyor: CPU'da 1, GPU'da 32.

- **CUDA:** NVIDIA kartlarında genel hesap yapmayı sağlayan yazılım katmanı. PyTorch'un CUDA'lı sürümü imajı 2,1 GB'tan 9,6 GB'a çıkarıyor. Bu yüzden ayrı imaj.
- **VRAM:** ekran kartının kendi belleği. Sende 6 GB var; iki model 2,4 GB kullanıyor. Kalanı M3'te yerel dil modeline lazım olacak.
- **float16:** sayıları 32 yerine 16 bitle tutmak. Bellek yarıya iner, GPU'da hızlanır. Vektörler neredeyse aynı kalıyor (benzerlik en az 0,9997). Gün 16'da denediğimiz int8'de bu 0,93'e düşüyordu.

Vektörler aynı olduğu için cihazı `config_hash`'e koymadık. GPU'ya geçince belgeleri yeniden işlemek gerekmez.

## 5. Docker ve GPU

[docker-compose.gpu.yml](../../docker-compose.gpu.yml) yalnızca farkları yazar: başka imaj, `DEVICE: cuda`, kart erişimi. GPU'su olmayan biri bu dosyayı hiç kullanmaz.

Aynı paketin iki sürümü (CPU ve CUDA) aynı anda kurulamaz. `pyproject.toml` içinde bunu `conflicts` ile belirttik; uv ikisini de ayrı ayrı kilitliyor.

## 6. Sessizce yok sayma

Reranker kapalıyken `rerank: true` gelirse ne yapmalı?

- Yok sayıp normal sonuç dönmek: kullanıcı rerank çalıştı sanır.
- **Hata vermek:** bizim seçimimiz, `400 reranking_disabled`.

Bu proje ölçüm yapıyor. "Rerank'li deney" diye raporladığımız şeyin aslında rerank'siz çalışmış olması, en kötü türden hata olurdu: fark edilmeyen.

## 7. İşe yaradı mı?

14 soruda (hibrit aramadan sonra):

| | Doğru sayfa 1. sırada | İlk 5'te |
|---|---|---|
| Reranker yok | 11 | 13 |
| Reranker var | 11 | 14 |

Yani henüz belirgin bir kazanç yok. Üstelik yalnızca anlam araması 13 ve 14 ile hepsinden iyi. İki olası sebep:

- Belge küçük (71 parça), sorular kolay. Zaten doğru olan sıralamada iyileştirecek yer az.
- 14 soru, gerçek bir farkı görmeye yetmez.

"Pahalı model mutlaka iyidir" diye varsayılan yapmadık. Gün 21'de 5 belge ve 40 soruyla tekrar bakacağız.

## Kendin dene

```powershell
docker compose -f docker-compose.yml -f docker-compose.docling.yml -f docker-compose.gpu.yml up -d --build
```

http://127.0.0.1:8000/docs adresinde aynı soruyu `"rerank": false` ve `"rerank": true` ile gönder. Her sonuçta `dense`, `sparse` ve `rerank` sıralarını karşılaştır.

## Sorular

1. Cross-encoder neden daha isabetli olabilir? Neden bütün parçalarda kullanmıyoruz?
2. İlk aşamanın kaçırdığı parçayı reranker neden kurtaramaz?
3. Batch neden GPU'da faydalı, CPU'da zararlı?
4. Cihaz neden `config_hash`'in içinde değil?
5. Reranker kapalıyken isteği yok saymak neden tehlikeli?
6. Spike nedir, burada bize ne kazandırdı?
