# Gün 2: Veritabanı ve yetki

**Ne kurduk?** Altı tablo, bu tabloları oluşturan migration, kullanıcıyı tanıyan token sistemi ve bir kullanıcının başkasının verisini görmesini engelleyen kontrol.

Bir isteğin yolculuğu:

```
İstek + token
  → token geçerli mi?            değilse 401
  → kullanıcı var mı?            yoksa 401
  → bu workspace'in üyesi mi?    değilse 404
  → işi yap, cevabı döndür
```

---

## A. Veritabanı

### 1. Tablolar ve ilişkiler

- **Primary key (PK):** Satırın benzersiz kimliği.
- **Foreign key (FK):** Başka bir tablodaki satıra bağ. `documents.workspace_id`, var olan bir workspace'i göstermek zorundadır.
- **Çoktan çoğa ilişki:** Bir kullanıcı birçok workspace'te, bir workspace'te birçok kullanıcı olabilir. Bunu ara tablo çözer: `workspace_members`.
- **`ON DELETE CASCADE`:** Belge silinince sayfaları ve işleri de silinir, sahipsiz satır kalmaz.

```
users ──< workspace_members >── workspaces ──< documents ──< document_pages
                                                        └──< processing_jobs
```

`──<` "birden çoğa" demektir: bir belgenin çok sayfası olur.

**UUID nedir?** `88f28670-cfb4-...` gibi rastgele kimlik. 1, 2, 3 diye giden kimlikler tahmin edilebilir, UUID pratikte edilemez. Yine de güvenliği UUID sağlamaz, yetki kontrolü sağlar.

### 2. ORM ve SQLAlchemy

**ORM** (Object-Relational Mapping), tabloları Python sınıfı, satırları nesne olarak kullanmamızı sağlar.

```python
class Workspace(Base):
    __tablename__ = "workspaces"
    name: Mapped[str] = mapped_column(String(120))
```

ORM, SQL bilme ihtiyacını kaldırmaz. Yavaş bir sorguyu anlamak için üretilen SQL'i okuyabilmen gerekir.

Kod: [models/](../../backend/app/db/models/)

### 3. Kısıtlar (constraints)

Kurallar neden Python'da değil veritabanında? Çünkü iki istek **aynı anda** gelebilir:

```
İstek A: "Bu dosya var mı?" → yok
İstek B: "Bu dosya var mı?" → yok
İstek A: ekle
İstek B: ekle        ← çift kayıt
```

Buna **race condition** (yarış durumu) denir. Veritabanındaki `UNIQUE` kısıtı ikinci eklemeyi kesin olarak reddeder.

| Kısıt | Bizdeki örnek |
|---|---|
| `NOT NULL` | Dosya adı boş olamaz |
| `UNIQUE` | Aynı workspace'te aynı checksum iki kez olamaz |
| `CHECK` | `status` yalnızca dört değerden biri olabilir |
| `FOREIGN KEY` | Belge, olmayan bir workspace'e ait olamaz |

**Checksum:** Dosya içeriğinin parmak izi (SHA-256). İçerik aynıysa checksum da aynıdır, dosya adı farklı olsa bile.

### 4. İndeksler

İndeks, kitabın arkasındaki dizin gibidir: aranan satırı bütün tabloyu okumadan buldurur. Bedeli, yazmanın biraz yavaşlaması ve ek disk alanıdır. Bu yüzden her sütuna değil, gerçekten arama yaptığımız sütunlara konur.

Üç özel örnek:

- **Bileşik indeks:** `(workspace_id, created_at DESC, id)`. "Bu workspace'in en yeni belgeleri" sorgusu için. Sütun sırası önemlidir.
- **İfade indeksi:** `lower(email)` üzerinde unique. `Elif@x.com` ile `elif@x.com` aynı hesap sayılır.
- **Kısmi (partial) indeks:** Yalnızca `queued` ve `running` işlerde unique. Aynı belge için iki **aktif** iş olamaz, ama eski başarısız işler geçmişte kalabilir.

### 5. Migration ve Alembic

Tablo yapısı zamanla değişir. **Migration**, bu değişikliğin kod olarak yazılmış ve sıralı halidir. Git kodun geçmişini tutar, migration'lar veritabanı yapısının geçmişini.

- `upgrade`: değişikliği uygular.
- `downgrade`: geri alır.
- **autogenerate:** Alembic modellerle veritabanını karşılaştırıp taslak üretir. Taslak her zaman okunmalıdır. Örneğin sütun adını değiştirirsen bunu "eskisini sil, yenisini ekle" sanabilir ve veri kaybolur.

Testimiz boş veritabanında `upgrade → downgrade → upgrade` yapıyor, sonra modellerle migration'ların aynı olduğunu doğruluyor. Birisi modeli değiştirip migration yazmayı unutursa CI hata verir.

**Altın kural:** Paylaşılmış bir migration düzenlenmez, yenisi eklenir. Başkasının veritabanında eskisi çoktan çalışmıştır.

Kod: [migrations/versions/](../../backend/migrations/versions/), [test_migrations.py](../../backend/tests/integration/test_migrations.py)

### 6. Session ve transaction

- **Transaction:** Ya hepsi ya hiçbiri. Kullanıcı eklendi ama workspace eklenirken hata çıktıysa ikisi de geri alınır.
- **`commit`:** Değişiklikleri kalıcı yapar.
- **`rollback`:** Hepsini geri alır.
- **`flush`:** SQL'i veritabanına gönderir ama kalıcı yapmaz. Yeni satırın UUID'sini commit etmeden öğrenmek için kullandık.
- **Session:** SQLAlchemy'de bu işlemlerin yürüdüğü çalışma alanı. Her istek kendi session'ını alır.
- **Connection pool:** Bağlantı açmak pahalıdır, bu yüzden açık bağlantılar saklanıp tekrar kullanılır.

Kod: [session.py](../../backend/app/db/session.py)

### 7. Repository pattern

Veritabanı sorgularını API kodundan ayırıp tek yerde toplamaktır. Bizdeki en önemli faydası güvenlik: `DocumentRepository` içinde yalnızca ID ile belge getiren bir fonksiyon **bilerek yok**. `user_id` vermek zorunlu olduğu için yetki kontrolünü unutmak zorlaşır.

Kod: [documents.py](../../backend/app/db/repositories/documents.py)

---

## B. Kimlik ve yetki

### 8. Authentication ve authorization

| | Soru | Bizde | Hata |
|---|---|---|---|
| **Authentication** (kimlik doğrulama) | Sen kimsin? | `get_current_user` | 401 |
| **Authorization** (yetkilendirme) | Buna iznin var mı? | `require_workspace_member` | 404 |

**Neden 403 değil 404?** 403 "bu var ama sana yasak" demektir ve verinin varlığını ele verir. 404 ile yabancının workspace'i, hiç olmayan bir workspace ile aynı görünür.

### 9. JWT

**JWT** (JSON Web Token), sunucunun imzaladığı küçük bir kimlik kartıdır. Üç parçası vardır: `header.payload.signature`.

- **`sub`:** Token kime ait.
- **`exp`:** Ne zaman geçersiz olacak.
- **İmza:** Payload değiştirilirse imza tutmaz, token reddedilir.

Bilmen gereken üç nokta:

1. **JWT şifreli değildir, imzalıdır.** İçini herkes okuyabilir, o yüzden içine gizli bilgi konmaz.
2. **Secret sızarsa** herkes istediği kullanıcı adına token üretebilir. Örnek secret repoda herkese açık olduğu için uygulama onu production modunda kabul etmez.
3. **Algoritmayı biz sabitleriz** (`HS256`). Token'ın kendi `alg` bilgisine güvenilirse saldırgan `none` yazıp imzasız token kabul ettirebilir. Bunun testi var.

JWT'nin zayıf yanı: süresi dolana kadar tek tek iptal etmek zordur. Biz her istekte kullanıcının hâlâ var olduğuna bakıyoruz, yani silinen kullanıcının token'ı çalışmaz.

Kod: [security.py](../../backend/app/core/security.py)

### 10. Bearer token

Token her istekte başlıkta gönderilir:

```
Authorization: Bearer eyJhbGciOi...
```

"Bearer", "taşıyan" demektir: token'ı elinde tutan kişi sen sayılırsın. Bu yüzden token da şifre gibi korunur.

### 11. Dependency injection

FastAPI'de bir fonksiyon neye ihtiyacı olduğunu yazar, FastAPI onu hazırlayıp verir:

```python
@router.get("/me")
def me(user: CurrentUser, db: DbSession) -> MeResponse: ...
```

`CurrentUser` yazmak, token kontrolünün çalışması için yeterlidir. Kontrol geçmezse `me` hiç çağrılmaz. Testlerde de gerçek parçanın yerine test parçası takmayı kolaylaştırır.

Kod: [deps.py](../../backend/app/api/deps.py)

### 12. Multi-tenancy ve tenant izolasyonu

Birçok müşterinin (tenant) aynı sistemi kullanması **multi-tenancy**, birinin diğerinin verisini görememesi **izolasyondur**. Bizde tenant'ın karşılığı workspace.

Bu kontrolün unutulduğu açığa **IDOR** veya **BOLA** denir: adresteki ID'yi değiştirip başkasının verisini görmek. OWASP API güvenlik listesinde birinci sıradadır.

---

## C. Test teknikleri

- **Ayrı test veritabanı:** Testler `docgauge_test` oluşturup sonunda siler, geliştirme verine dokunmaz.
- **Test başına rollback:** Her test bir transaction içinde çalışır ve sonunda geri alınır. Testler birbirini etkilemez.
- **Neden SQLite değil?** Daha kolay olurdu, ama `JSONB` gibi PostgreSQL özelliklerini ve gerçek davranışı denemiş olmazdık.
- **Fixture:** Testin ihtiyacını hazırlayan fonksiyon, örneğin `make_user`.
- **Mutation testing fikri:** Testin işe yaradığını anlamak için kodu bilerek bozarsın. Kullanıcı filtresini sildik, izolasyon testi hata verdi. Demek ki test gerçekten koruyor.
- **Idempotent:** Bir kez de on kez de çalışsa sonucun aynı olması. `seed-dev` ikinci çalışmada yeni kullanıcı açmaz. Gün 5'teki worker için bu kavram çok önemli olacak.

## Kendini sına

1. Çift kaydı önlemek için Python'da "var mı?" diye bakmak neden yetmez?
2. `flush` ile `commit` arasındaki fark nedir?
3. Birisi JWT'nin içindeki `sub` değerini değiştirirse ne olur? Neden?
4. 401 ile 404'ü hangi durumlarda döndürüyoruz? Neden 403 kullanmadık?
5. Kısmi unique indeks yerine normal unique indeks koysaydık, başarısız bir işi tekrar denerken ne olurdu?
6. Paylaşılmış bir migration dosyasını düzenlemek neden tehlikelidir?

## Mülakat cümlesi

> "Workspace izolasyonunu sorgu seviyesinde uyguladım: repository'de kullanıcı kimliği olmadan belge getiren bir metot yok. Yetkisiz erişim 404 dönüyor, böylece kaydın varlığı sızmıyor. Filtreyi kaldırınca başarısız olan bir entegrasyon testiyle de bunu doğruladım."
