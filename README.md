# Polish Deal Hunter

Polonya'daki ~230 e-ticaret sitesini senin filtrelerine göre (ürün, marka, cinsiyet, beden, renk, fiyat) tarar.
**Sadece daha önce göndermediği** ürünleri gönderir. Bilgisayarında da çalışır (günde 3 kez, `schedule`), GitHub Actions üzerinde de (günde 3 kez).
Telegram'dan /new ile yönetilir: bot soruları sorar, her takip için grupta ayrı bir konu açar, GitHub Actions günde 3 kez tarayıp ürünleri o konuya yollar.

## Kurulum

```powershell
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m playwright install chromium   # yalnızca Google Chrome kurulu değilse gerekir
```

## Kullanım

```powershell
# 1) Yeni bot (abonelik) oluştur: Telegram'daki gibi 6 soruluk sihirbaz
.venv\Scripts\python -m dealhunter new

#    veya tek komutla:
.venv\Scripts\python -m dealhunter add kurtka --brands "The North Face, Helly Hansen, Columbia" --genders "meskie, unisex" --sizes "M, L" --colors hepsi --price 900

# 2) Şimdi tara (önce --dry-run ile kaydetmeden görmek istersen)
.venv\Scripts\python -m dealhunter run --dry-run
.venv\Scripts\python -m dealhunter run

# 3) Sürekli çalıştır: her gün 08:00, 14:00, 20:00
.venv\Scripts\python -m dealhunter schedule --now
```

Diğer komutlar:

| Komut | Ne yapar |
|---|---|
| `list` | abonelikler ve kaçar ürün gönderildiği |
| `pause ID` / `resume ID` / `delete ID` | aboneliği durdur / devam ettir / sil |
| `reset-seen ID` | "gönderildi" geçmişini sil (her şeyi baştan gönderir) |
| `sites [--failed]` | hangi site çalışıyor, hangi modda (http/browser), son hata |
| `discover [--domain X] [--force]` | sitelerin arama adresini otomatik bul (ilk taramada kendiliğinden yapılır) |
| `test-site DOMAIN SORGU` | tek siteyi dene, çıkan ürünleri göster |
| `browser-login DOMAIN` | görünür Chrome açar, CAPTCHA'yı bir kez elle geçersin, çerez profilde kalır |

## Nasıl çalışıyor

1. **Site seçimi**: `dealhunter/sites.yaml` içindeki siteler kategorilere ayrılmış durumda (sport, fashion, electronics, home, beauty, books_hobby, kids, grocery, marketplace). Anahtar kelimeye göre ilgili gruplar seçiliyor. Örneğin `kurtka` için sport + fashion + marketplace taranıyor. Tek markalı mağazalar (thenorthface.pl, columbiasportswear.pl…) ancak o marka istenmişse taranıyor.
2. **Arama adresi**: `sites.yaml`'da `search:` verilmişse o kullanılıyor. Verilmemişse otomatik bulunuyor (schema.org SearchAction, sitedeki arama formu, yaygın kalıplar) ve veritabanında saklanıyor. Bulunan adres üst üste 3 kez hata verirse yeniden aranıyor.
3. **Sayfa çekme**:
   - Önce `curl_cffi` ile gerçek Chrome'un TLS/HTTP2 parmak iziyle istek atılıyor. Hızlı ve sitelerin çoğunda geçiyor.
   - Engellenirse ya da ürünler JavaScript ile yükleniyorsa, kurulu Google Chrome Playwright ile açılıyor (kalıcı profil, ekran dışı pencere). Cloudflare/Turnstile kontrolleri burada geçiliyor.
   - Her sitenin hangi modda çalıştığı hatırlanıyor.
4. **Ürün çıkarma** (siteye özel kod yok):
   - JSON-LD (schema.org Product/ItemList)
   - Sayfaya gömülü JSON durumları (Next.js/Nuxt/Redux)
   - Genel "ürün kartı" algoritması: fiyat → aynı ebeveyn altında tekrar eden kart → başlık, link, resim, eski fiyat
   - "Son 30 günün en düşük fiyatı" (Omnibus), kargo, taksit ve "-100 zł" rozetleri ayıklanıyor.
5. **Filtre ve normalizasyon** (`normalize.py`):
   - Ürün türü eşleşmesi (kurtka → kurtk*, parka, softshell…)
   - Marka takma adları (TNF = The North Face)
   - Cinsiyet (męska/damska/unisex/dziecięca)
   - Renk (czarny/czarna/black/siyah → black)
   - Beden (XXL=2XL, 43 ↔ 43 1/3)
   - Fiyat aralığı
   - Ürün bilgisi bilinmiyorsa (renk ya da cinsiyet yazmıyorsa) ürün elenmiyor.
6. **Beden kontrolü**: Liste sayfasında beden bilgisi yoksa ürün sayfası açılıp stoktaki bedenler okunuyor (JSON-LD varyantları ya da beden seçici). Sonuç 10 saat önbellekte tutuluyor. Doğrulanamazsa ürün "beden doğrulanamadı" notuyla gönderiliyor (`SIZE_UNKNOWN_POLICY=skip` ile bu davranış kapatılabilir).
7. **Tekrar göndermeme**: Her gönderilen ürün, takip parametreleri temizlenmiş URL'siyle ve site+başlık+fiyat anahtarıyla `seen` tablosuna yazılıyor. Bir sonraki taramada aynı ürün bir daha gönderilmiyor. İstersen `NOTIFY_PRICE_DROPS=true` ile, gönderilmiş bir ürün %10+ ucuzlarsa tekrar gönderiliyor.
8. **İlk tarama**: Yeni bir abonelik ilk taramada yüzlerce, hatta binlerce eşleşme bulabiliyor. Telegram'ı doldurmamak için bunların en iyi 40'ı gönderiliyor (önce bedeni doğrulanmışlar, sonra en büyük indirim), kalanlar "görüldü" olarak kaydediliyor. Sonraki taramalarda sadece yeni çıkan ilanlar geliyor.

## Ayarlar

Hepsi ortam değişkeniyle değiştirilebilir (`DEALHUNTER_<AD>`, tam liste `dealhunter/config.py` içinde):

| Değişken | Varsayılan | |
|---|---|---|
| `DEALHUNTER_RUN_TIMES` | `08:00,14:00,20:00` | tarama saatleri |
| `DEALHUNTER_HTTP_WORKERS` | `12` | paralel site |
| `DEALHUNTER_PER_DOMAIN_DELAY` | `1.5` | aynı siteye istekler arası saniye |
| `DEALHUNTER_BROWSER_ENABLED` | `true` | Chrome yedeği |
| `DEALHUNTER_BROWSER_HEADLESS` | `false` | headless Cloudflare'e takılıyor; pencere ekran dışında açılır |
| `DEALHUNTER_SIZE_UNKNOWN_POLICY` | `send` | `send` / `skip` |
| `DEALHUNTER_NOTIFY_PRICE_DROPS` | `false` | ucuzlayanı tekrar gönder |
| `DEALHUNTER_SEARCH_PER_BRAND` | `true` | her marka için ayrı arama ("kurtka columbia") |
| `DEALHUNTER_FIRST_RUN_MAX` | `40` | yeni aboneliğin ilk taramasında en iyi N ürünü gönderir, kalanları "görüldü" sayar (`0` = hepsini gönder) |
| `DEALHUNTER_MAX_DEALS_PER_RUN` | `60` | sonraki taramalarda tek seferde en fazla N mesaj gönderir, kalanlar bir sonraki taramada gelir |
| `DEALHUNTER_RETRY_DISCOVERY_DAYS` | `7` | arama adresi bulunamayan siteyi N gün boyunca tekrar denemez (`discover` komutu bu süreyi beklemez) |

### Siteye elle arama adresi eklemek

Otomatik keşif bir siteyi bulamazsa `dealhunter/sites.yaml` dosyasına `search:` satırı eklenebilir. `{q}` yerine arama kelimesi geliyor. Erkek ve kadın listeleri ayrı sayfalardaysa liste olarak verilebilir:

```yaml
  - {domain: answear.com, cats: [fashion, sport], search: ["https://answear.com/k/on?q={q}", "https://answear.com/k/ona?q={q}"]}
  - {domain: zara.com/pl, cats: [fashion], brand: "Zara", search: "https://www.zara.com/pl/pl/search?searchTerm={q}", mode: browser}
```

`mode: browser` siteyi doğrudan Chrome ile açar. `enabled: false` siteyi tamamen kapatır.

## Telegram + GitHub kurulumu

Kullanım şöyle olacak:
1. Telegram grubunun **General** konusunda bota `/new` yazıyorsun.
2. Bot soruları sırayla soruyor: ürün → marka → cinsiyet → beden/numara → renk → fiyat → onay.
3. "evet" deyince grupta **yeni bir konu (kanal)** açılıyor, örneğin `Kurtka | The North Face, Columbia | M, L | 900 PLN`, ve oraya "🎯 Filtreleriniz Alındı!" yazılıyor.
4. Filtreler GitHub reposuna `subscriptions/*.json` olarak kaydediliyor ve ilk tarama hemen başlıyor.
5. GitHub Actions bundan sonra her gün 08:23, 14:23 ve 20:23'te (Varşova, kış saati) bütün siteleri tarıyor. GitHub bir seferi atlarsa Worker ~1,5 saat sonra taramayı kendisi başlatıyor. Yeni bulunan ürünler linkleriyle o konuya geliyor. Aynı ürün bir daha gelmiyor.

```
Telegram ──/new, cevaplar──▶ Cloudflare Worker (sohbet botu, 7/24)
                                 │ konu açar, subscriptions/*.json yazar, taramayı tetikler
                                 ▼
                             GitHub repo ──▶ GitHub Actions (günde 3 kez + anlık)
                                                 │ siteleri tarar
Telegram konusu ◀──── ürün mesajları ────────────┘
```

Kanal içindeki komutlar: `/tara` (şimdi tara), `/filtre`, `/durdur`, `/devam`, `/sil`. Her yerde çalışanlar: `/liste`, `/iptal`.

### 1) Telegram

1. @BotFather → `/newbot` → token'ı al. Aynı yerde `/setprivacy` → botunu seç → **Disable**. Bu adım, botun gruptaki cevaplarını okuyabilmesi için gerekli.
2. Grup ayarlarından **Topics (Konular)** açık olsun.
3. Botu gruba ekle ve **yönetici** yap. **Manage Topics / Konuları yönet** izni açık olsun.

### 2) GitHub

1. Bu klasörü yeni bir **public** repo olarak push'la (`main` dalı).
2. Repo → Settings → Secrets and variables → Actions → **New repository secret**: `TELEGRAM_BOT_TOKEN` = bot token'ı.
3. Repo → Settings → Actions → General → Workflow permissions: **Read and write permissions**.
4. Worker için bir token oluştur: GitHub → Settings → Developer settings → Fine-grained tokens. Sadece bu repo seçili olsun. İzinler: **Contents: Read and write**, **Actions: Read and write**.

### 3) Cloudflare Worker (ücretsiz)

```powershell
cd worker
npm install
npx wrangler login
npx wrangler kv namespace create STATE        # çıkan id'yi wrangler.toml'daki KV_NAMESPACE_ID yerine yaz
# wrangler.toml içinde GITHUB_REPO = "kullanici/repo" yap
npx wrangler secret put BOT_TOKEN
npx wrangler secret put GITHUB_TOKEN          # 2. adımdaki fine-grained token
npx wrangler secret put WEBHOOK_SECRET        # rastgele uzun bir metin
npx wrangler deploy                           # https://dealhunter-bot.<hesap>.workers.dev adresini verir

$env:BOT_TOKEN="..."; $env:WEBHOOK_SECRET="..."; $env:WORKER_URL="https://dealhunter-bot.<hesap>.workers.dev"
node set-webhook.mjs                          # Telegram'a Worker adresini bildirir, komut menüsünü kurar
```

Gruba `/new` yaz, bot cevap veriyorsa kurulum tamam. Botu sadece kendi grubunda kullanmak için grubun id'sini (`-100...`) `wrangler.toml`'daki `ALLOWED_CHAT_IDS`'e yazıp `npx wrangler deploy` ile yeniden yükle.

### Bilmen gerekenler

- **Durum saklama**: "Gönderildi" geçmişi her taramadan sonra repodaki `state` dalına tek dosya olarak yazılıyor (`dealhunter.db`). Bu dalı silersen geçmiş sıfırlanır.
- **Repo public**: Abonelik dosyaları ve `state` dalı herkese görünür. Token'lar görünmez, GitHub Secrets ve Cloudflare'de duruyor.
- **60 gün kuralı**: GitHub, 60 gün boyunca hiç commit almayan public repolarda zamanlanmış taramayı kapatıyor. Bot her `/new`, `/durdur` ya da `/sil` işleminde commit atıyor. Uzun süre hiçbir şeyi değiştirmezsen Actions sekmesinden **Enable workflow** demen gerekebilir.
- **GitHub sunucularının IP'si**: Bazı siteler (özellikle bot korumalı olanlar) veri merkezi IP'lerini kendi bilgisayarına göre daha sık engelliyor. Hangi sitelerin çalıştığını her çalışmanın loglarında görebilirsin (Actions → çalışma → "Tara ve Telegram'a gönder").
- **Aynı anda iki tarama**: Çalışmazlar, sırayla çalışırlar. Kısa sürede çok sayıda `/new` ve `/tara` gelirse bazı anlık taramalar birleşebilir. Atlanan abonelik bir sonraki planlı taramada çalışır.
- Worker'daki cevap kontrolleri `worker/src/vocab.json` dosyasını kullanıyor. Bu dosya `normalize.py`'den üretiliyor. Renk ya da cinsiyet sözlüğünü değiştirirsen `python -m dealhunter export-vocab` çalıştır.

### Kendi kodunla bağlamak (opsiyonel)

Worker kullanmak istemezsen aynı parçalar Python'da da var: `dealhunter.wizard.Wizard` (soru-cevap akışı) ve `dealhunter.telegram.TelegramNotifier` (gönderim, `sub.chat_ref = "chat_id:topic_id"`).

## Windows'ta arka planda çalıştırmak

`schedule` komutunu açık bırakmak istemiyorsan Görev Zamanlayıcı'ya tek seferlik `run` komutunu 3 saat için ekleyebilirsin:

```powershell
$bat = "$PWD\dealhunter.bat"
foreach ($t in "08:00","14:00","20:00") {
  schtasks /Create /SC DAILY /ST $t /TN "DealHunter $($t.Replace(':',''))" /TR "`"$bat`" run" /F
}
```

`dealhunter.bat` kendi klasörüne geçip venv içindeki Python'u kullanıyor; bütün komutlar `dealhunter.bat run`, `dealhunter.bat list` gibi onunla da çalışıyor.

## Testler

```powershell
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

Worker testleri: `cd worker && npm test`
