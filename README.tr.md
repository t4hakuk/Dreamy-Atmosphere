# Dreamy Atmosphere 0.2.4 — Dreamy V2 2.4.3

## Kullanım

1. Finder’da `DreamyAtmosphere.app` dosyasını aç.
2. Bir fotoğraf sürükle veya **Fotoğraf Seç…** düğmesini kullan. **Blender Projesi Oluştur** düğmesine bas. Varsayılan çıktı konumu `~/Pictures/Dreamy Atmosphere`. Klasör simgesinden başka bir yer seçebilirsin.
3. **Compositing** çalışma alanı, fotoğrafın Viewer önizlemesi ve üç bağlı Bloom düğümüyle açılır. Düzenlemeyi bitirdiğinde sağdaki **Dreamy’ye Aktar** düğmesine bas.
4. Hedef Blender penceresinin görüntü düzenleyicisinde **Dreamy V2** sekmesinden **Orijinal**, **3B** veya **Sonrası** görünümüne geç. **Orijinal**, içe aktarılan çalışma dokusunu gösterir. **3B**, Bloom öncesi Cycles sonucunu açar. **Sonrası**, üç Bloom katmanını gösterir.
5. Bloom kontrolleri son 3B önizleme üzerinde yeniden hesaplanır. Emission, yansıma, pus veya örnek sayısını değiştirdiğinde **3B önizlemeyi hesapla** düğmesini kullan. **Fotoğraf dışa aktar…** ile dosya adını, klasörü, biçimi, çözünürlüğü ve maksimum örneği seç. %100 fotoğrafın özgün piksel boyutudur. JPEG (8 bit) veya PNG (16 bit) arka planda seçtiğin konuma yazılır. Render aşaması, süre ve iptal düğmesi Dreamy V2 panelinde görünür.
6. Sonraki oturumda uygulamadaki **Blender Dosyası Aç…** ile `Dreamy.blend` dosyasını aç. Bu akış V2 panelini o Blender oturumuna yükler.

## Metal GPU denemesi

Mevcut bir Dreamy projesini uygulamadan aç ve **Metal GPU** düğmesine bas. Bu işlem güncel 3B önizleme çözünürlüğü ve örnek sayısı ile bir Blender çalışanı başlatır. Hata veya 90 saniye boyunca ilerleme bildirilmeyen GPU işleminde CPU ile aynı önizleme yeniden hesaplanır. İptal düğmesi işlemi durdurur. Ayrıntılar proje klasöründeki `MetalPreview.log` dosyasındadır. Yeni projelerde Otomatik mod Metal’i dener; normal önizleme yaklaşık 1280 px. Mevcut projelerde **Dengeli Metal önizleme · ~1280 px** düğmesi 8 örnek ile aynı hedefi seçer. CPU ve GPU önizlemeleri ayrı işlemde çalışır. Dışa aktarımda **Otomatik (Metal öncelikli)**, **Metal GPU** veya **CPU** seçilebilir. Metal hata verirse ya da 180 saniye ilerleme bildirmezse CPU ile devam eder. Hazır doğrusal 3B ışık dosyası varsa yeniden kullanılabilir.

## Detay korumalı dışa aktarım

İsteğe bağlı **Detay korumalı (%50 3B)**, 3B ışık ve atmosferi uzunluk olarak çıktı çözünürlüğünün yarısında hesaplar; özgün fotoğrafın yüksek frekanslı detayını tam çıktı boyutunda yeniden birleştirir. Bloom ve kromatik aberasyon nihai boyutta hesaplanır. Bu yaklaşık optik bir yöntemdir; kamera kadrajı fotoğrafla hizalı değilse tam boy 3B kullanılır. **Tam çözünürlüklü 3B** seçeneği bütün ışık hesabını doğrudan çıktı boyutunda yapar. Güvenli varsayılan tam çözünürlüklü 3B modudur. Detay korumalı modda gürültülü atmosfer geçişleri yumuşatılıp orijinal görüntünün yüksek frekansları geri eklenir; orijinal çekimin greni kaldırılmaz. Varsayılan maksimum örnek 32'dir; daha yoğun pus için 64–128 denenebilir (süre artar).

## Atmosfer temizliği (0.2.3)

**Dreamy V2 → 1. 3B ışık ve atmosfer → Atmosfer temizliği**: varsayılan 0.75, 0 kapalı, 1 en yüksek temizleme. Bu kontrol Cycles renderı tekrarlamadan mevcut doğrusal 3B verisini kullanır; Fotoğraf kaynağında değil, 3B render üzerinden alınan Sonrası görünümünde etkilidir. Hem tam çözünürlüklü hem detay korumalı dışa aktarımda çalışır. Orijinal fotoğrafa genel bir gürültü filtresi uygulamak yerine hizalı fotoğraf rehberliğinde yerel geçirgenlik ve renkli ışık katkısını yaklaşık hesaplayıp yumuşatır. Kamera hizalı değilse temizleme devre dışı kalır. Önceden kaydettiğin projede yeni kontrolün başlangıç değeri 0.75'tir; 0 seçerek önceki işleyişe dönebilirsin.

Kalite önceliği: Atmosfer temizliği 0.75–1.00, maksimum örnek 32–64, Metal GPU veya Otomatik, Tam çözünürlüklü 3B; gerektiğinde 128 örnek. JPEG için %95–100; kayıpsız çıktı için 16 bit PNG. Bu düzeltme her fotoğrafta tüm lekeleri kaldırmayı garanti etmez ve gerçek fiziksel ışık katkısını tam olarak ayrıştırmaz.

## Kromatik aberasyon

Dreamy V2 → **3. Kromatik aberasyon** bölümünde **Etkin** kutusunu işaretle. **Subtle Cinema** başlangıç ayarıdır. Daha belirgin renk saçakları için **Expressive Cinema** kullan. Genel yoğunluk 1.5 ve en geniş saçak %0.8 değerine kadar ayarlanabilir. En geniş saçak kontrolü ana panelde yer alır. **Sonrası** görünümünde geçici gizleme düğmesiyle aynı Bloom sonucunu efektli ve efektsiz karşılaştırabilirsin. Boylamsal ayar için özgün Dreamy kamera kadrajını ve proje derinlik dosyalarını kullan. Projeyi Blender’da kaydedince ayarlar da saklanır.

## Tek tıkla Compositor aktarımı

Proje oluşturulduğunda uygulama fotoğrafa özel `Optik.blend` dosyasını Compositing ekranında öne getirir. **Dreamy’ye Aktar** düğmesi üst araç çubuğunda ve Dreamy yan panelinde bulunur. Eşleşen `Dreamy.blend` henüz açık değilse otomatik açılır, ayarları alır ve sonucu gösterir. Optik önizlemenin uzun kenarı varsayılan 2560 pikseldir. Dreamy yan panelinden 1920, 3072 veya özgün çözünürlük seçilebilir. Nihai dışa aktarım özgün proje fotoğrafını kullanır. Ayrı hazırlanmış bir kaynak için uygulamadaki **Blender Dosyası Aç…** düğmesini kullan.

Kaynakta o anda Viewer’a bağlı optik zincir ve renk yönetimi aktarılır. Düzenlemelerinin kaynak diske kaydedilmiş olması gerekmez. Hedefte Fotoğraf önizlemesi açılır ve 3B sahne korunur. Aktarılan ayarları kalıcı yapmak için hedef Dreamy projesini normal şekilde kaydet.

## 3B önizleme ve aktarılan optik

**3B önizlemeyi hesapla** yalnızca atmosfer önbelleğini ve bu önbellekten üretilen optik sonucu yeniler. Aktarılan zincirin seçimi, parametreleri ve Fotoğraf/3B render kaynak seçimi korunur. Fotoğraf görünümündeysen aynı görünüm açık kalır; yeni atmosfer ile aktarılan optiği bir arada görmek için **Sonrası → 3B render** seç. Fotoğraf ve 3B sonuçları farklı kaynak verilerinden üretildiğinden görünüşleri farklı olabilir.

## Blender Compositing ayarlarını aktar

1. Blender **Compositing** çalışma alanında fotoğrafını düzenle. Kullanmak istediğin zincirin ucunu **Viewer** düğümüne bağla ve kaynak `.blend` dosyasını kaydet.
2. Dreamy projesinde **Dreamy V2 → 4. Compositor aktarımı → Compositor .blend dosyası aktar…** üzerinden kaynak dosyayı seç. Tek bir ana görüntü varsa alanları boş bırakabilirsin. **Renk yönetimini de al** açıkken görünüm, Look, Exposure ve Gamma da aktarılır.
3. **Sonrası kaynağı → Fotoğraf** ile 1280, 1920, 3072 px veya özgün boyutta önizle. **3B render** ile atmosfer sonucu üzerinde aynı zinciri değerlendir. **Yerleşik / Aktarılan** ile iki optik zincir arasında geç.
4. **3. Kromatik aberasyon → Saçaklanmayı test et**, seçilen önizleme kaynağına geçici abartı uygular. **Test görünümünü ayarlara uygula** aynı değerleri kalıcı kontrollerde kullanır. Test vurgusu kendi başına dışa aktarılmaz. Fotoğraf kaynağında 3B atmosfer bulunmadığı için nihai 3B görsel farklı olabilir.

Aktarım, bağlı Viewer yolunu, Viewer yoksa bağlı ana görüntü çıkışını temel alır. Ana görüntü Dreamy girişine bağlanır. Kaynak zincirindeki düğüm değerleri ve bağlantılar düzenlenebilir kalır. İkinci bir sahnenin render geçişine, videoya, maskeye veya dosya çıktısına bağlı zincirler kapsam dışıdır. Aktarılan zincir açıkken Dreamy’nin yerleşik Bloom zinciri bypass edilir. Dreamy kromatik aberasyonu ayrı etkinleştirilebilir.

## Proje dosyaları

Her iş benzersiz bir klasör açar. `Photo.png` yönü düzeltilmiş sRGB çalışma dokusu, `DepthRaw.npy` modelin göreli derinlik çıktısı, `Depth16.png` derinlik görseli, `Preview.exr` doğrusal 3B önizleme ve `Preview.png` Bloom uygulanmış önizlemedir. `manifest.json` kullanılan model, aygıt ve dosyaları listeler. `Process.log` yerelde oluşturulur. Klasörü birlikte taşırsan önizleme yolları çalışmaya devam eder.

Uygulama mevcut `~/Documents/PhotoRelighting/Depth-Anything-V2` sanal ortamına, Base ağırlıklarına ve `/Applications/Blender.app` kurulumuna bağlanır. Kaynak fotoğraf ve eski Blender projeleri diskten okunur. Kullanıcı tercihlerine ve Blender’ın otomatik betik çalıştırma güvenlik ayarına yazılmaz. Kaldırmak için Finder’dan uygulamayı kaldırabilirsin. Oluşturduğun projeler seçtiğin çıktı klasöründe kalır.

## Kabul testleri

| Test | Sonuç |
| --- | --- |
| macOS arayüzünden fotoğraf seçme, proje üretme ve Blender’da açma | 400 × 260 JPEG ile doğrulandı. Derinlik MPS, Cycles CPU kullandı. |
| CPU ile tam işlem hattı | Aynı adlı Türkçe dosyalarda 400 × 260 yatay ve 260 × 400 dikey sahneler ayrı klasörlerde üretildi. Önceki 6240 × 4160 portre için de yeni bir sahne üretildi. |
| Blender 5.2.6 V2 kontrolleri | 27 socket, üç mute, eşik sıralaması, genel sıfırlama, karşılaştırma, 3B önizlemenin yenilenmesi ve kaydet/aç sonrası ayarlar test edildi. |
| Anlık optik önizleme | Bloom şiddeti değiştiğinde PNG pikselleri değişti. Giriş EXR’sinin SHA-256 değeri aynı kaldı. |
| Tam çözünürlük | Dikey testte 260 × 400, 16 bit RGB PNG üretildi. |
| Metal | Apple M5 gerçek portre sahnesinde 1310 × 873 (8 örnek) GPU önizlemeyi 5,11 sn, 6240 × 4160 detay korumalı JPEG (16 örnek) dışa aktarımı 36,19 sn içinde tamamladı. PNG 1560 × 1040 16 bit doğrulandı. Tam çözünürlüklü 3B önceki testte 94,88 sn. Süreler sahneye göre değişebilir. |
| İptal ve kaynak koruması | Arayüzden çalışan iş iptal edildi. Test fotoğraflarının, eski portre ve Blender dosyalarının SHA-256 değerleri korundu. |

## 0.2.2 doğrulama

Test vurgusu ve kalıcı parametrelerle aynı 1280 px kaynak üzerinde 16 bit PNG piksel verisi birebir eşleşti. 6K JPEG tüm kadraj ve yakın plan kırpımlarda incelendi; önceki ortadaki dikdörtgen/çift görüntü hatası görünmedi. Render boyutlandırma ve aynı boyutta alçak geçiren filtre kullanılıyor. Optik işlem Preview.exr dosyasını değiştirmedi. Bölgesel render gürültüsü azaltılır fakat her sahnede tamamen yok edilmesi garanti değildir.

## 0.2.3 doğrulama

Apple M5 GPU, Blender 5.2.6 LTS, portre kopyası, pus 0.085. 1560 × 1040 ve 16 örnekle hacim açık, denoiser kapalıyken parlak örnekleme noktaları; denoiser açıkken yumuşak lekeler gözlendi. Pus sıfırken söz konusu desen büyük ölçüde kayboldu. Aynı ham EXR üzerinde temizleme 0.75 ile seçilen karanlık alanda orta ölçekli parlaklık dalgalanmasının standart sapması 0.876'dan 0.774'e (yaklaşık %12 azalma), 1.0 ile 0.747'ye düştü. Bu yerel ölçümdür; tüm görüntünün gürültüsünü temsil etmez.

- 6240 × 4160 JPEG, detay korumalı 3B, 32 örnek, Metal: 49.2 sn; tam kadraj ve kulak/saç yakın planı incelendi.
- 1560 × 1040 PNG, tam 3B, 32 örnek, Metal: 12.06 sn; 16 bit doğrulandı.
- Aynı EXR üzerindeki temizleme ve dışa aktarım testlerinde Preview.exr SHA-256 değeri değişmedi.
- Yeni sürümün 6240 × 4160 tam 3B modu ayrıca süre ölçümünden geçirilmedi. Önceki ölçümler yeni sürüm garantisi değildir.
- Testler yerel proje kopyasında yapıldı.

## 0.2.4 doğrulama

Blender 5.2.6 LTS üzerinde CPU ile hem doğrudan hem de bağımsız arka plan 3B önizleme işçisinden sonra aktarılan düğüm grubunun kimliği, seçili zincir, ayarlanan Bloom Strength, renk yönetimi, Fotoğraf kaynağı ve PreviewOptics.png SHA-256 değeri değişmedi. Yeni Preview.exr oluştu. 3B render kaynağına elle geçildiğinde aktarılan zincirin görsel sonucu değiştirdiği doğrulandı; tekrar 3B hesaplandığında RAW seçimi de korundu. Bu değişiklikte Metal render ayrı yeniden benchmark edilmedi.

## Sürüm sınırları

Çalışma dokusu 8 bit sRGB üretilir. Alfa varsa siyah üzerine birleştirilir. Görüntü kod çözücülerinin desteklediği ek biçimler içe aktarılabilir. RAW ve 16 bit geniş gamut fotoğraflar için renk doğruluğu bu sürümde doğrulanmadı. Çok büyük dosyalarda bellek ve render süresi artar.

Tek fotoğraftan üretilen yüzey, orijinal kamera kadrajına göre örneklenmiş yaklaşık bir 2.5B kabartmadır. Fotoğrafın aydınlık pikselleri renkli emitter olarak yorumlanır. Yüzeyin ve kameranın ayarları Blender’da düzenlenebilir.

## Kaynak

Kaynak paketi SwiftUI arayüzünü, derinlik işleyicisini, Blender üreticisini, V2 panelini ve kabul testini içerir. Apple Command Line Tools ile `zsh ./build.zsh /mutlak/yol/DreamyAtmosphere.app` komutu uygulamayı yeniden derler.
