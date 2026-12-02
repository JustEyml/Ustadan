# UstaBilik

Ustanın qısa izahını agentlər vasitəsilə yoxlanılmış iş təlimatına çevirir, təlimatı QR kodla avadanlığa bağlayır. Yeni operator QR-ı skan edir, təlimatı oxuyur və ya dinləyir, attestasiyadan keçir, sonra addımları icra edir və suallar verir. Cavabı təlimatda olmayan suallar ustaya qayıdır və təlimatın yeni versiyası yaranır.

Arxitektura sənədi: https://claude.ai/artifact/RFjA4nykZ1i9CJ7VBAsMcV

## İşə salma

```bash
python -m venv venv && source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                  # açarları yazın (könüllü)
./run.sh                                              # Windows: python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

- Usta paneli: http://localhost:8000
- Operator səhifəsi: QR kodu skan edin və ya `http://localhost:8000/op/<id>` ünvanını açın.

### Pulsuz AI: Google Gemini açarı (tövsiyə olunur)

1. https://aistudio.google.com/apikey ünvanını açın və Google hesabınızla daxil olun.
2. **"Create API key"** düyməsini basın. Kart və ödəniş tələb olunmur.
3. Açarı kopyalayıb `.env` faylına yazın: `GEMINI_API_KEY=AIza...`
4. Serveri yenidən işə salın. Yuxarıda "Gemini · gemini-3.5-flash-lite" yazısı görünməlidir.

Pulsuz limit gündəlik sorğu sayı ilə məhduddur. Bir tam demo (təlimat, cavablar, təsdiq, 3 sual) təxminən 8-10 sorğu edir. Əsas modelin limiti bitsə, sistem avtomatik `gemini-3.8-flash`-a keçir. Hakatondan əvvəl çox məşq edəcəksinizsə, məşqi offline demo rejimində edin və Gemini-ni yarışma günü üçün saxlayın. Limitlərinizi https://aistudio.google.com/rate-limit səhifəsində görə bilərsiniz.

`.env` faylı layihə qovluğunda olmalıdır (`app` qovluğunun yanında). Proqram onu özü oxuyur, hansı əmrlə işə salınmasından asılı deyil. Windows Notepad faylı `.env.txt` kimi saxlayıbsa, o da qəbul olunur. `.env`-i dəyişdikdən sonra serveri dayandırıb (Ctrl+C) yenidən işə salın.

Usta panelinin yuxarısındakı zolaq hansı rejimin aktiv olduğunu göstərir. **"AI-ni yoxla"** düyməsi AI-yə test sorğusu göndərir və xəta olsa, dəqiq səbəbi yazır (məsələn, açar səhvdir və ya limit bitib).

**Açar olmadan** sistem offline demo rejimində işləyir (yuxarıda "Demo rejimi" yazılır). Bu rejimdə AI yoxdur: mətn sadə qaydalarla addımlara, rəqəmlərə (bar, °C, saniyə), yoxlamalara və "…olarsa" hallarına bölünür. Nəticə AI qədər dəqiq deyil, ona görə yarışmada Gemini ilə işləyin. Zalda internet olmasa ehtiyat variant budur. Məcburi açmaq üçün: `LLM_MODE=mock`.

**Claude ilə (ödənişli, könüllü):** `.env` faylına `ANTHROPIC_API_KEY` yazın, `GEMINI_API_KEY`-i boş saxlayın və ya `LLM_MODE=claude` yazın. Model: `claude-opus-5-5`, `CLAUDE_EFFORT=low` (sürətli). Keyfiyyət daha vacibdirsə `medium` edin.

## Telefondan QR ilə açmaq

Telefon və noutbuk eyni Wi-Fi şəbəkəsindədirsə, `.env`-də `PUBLIC_URL=http://<noutbukun-IP>:8000` yazın. Fərqli şəbəkədədirlərsə, tunel açın:

```bash
cloudflared tunnel --url http://localhost:8000     # verdiyi https ünvanını PUBLIC_URL-ə yazın
```

Səs tanıma (🎤) brauzerdə yalnız `https` və ya `localhost` üzərində işləyir, ona görə telefonda tunel ünvanından istifadə edin. Ən yaxşı nəticə Chrome-dadır.

## Səs

- **Danışığı mətnə çevirmə:** brauzerin SpeechRecognition-u, `az-AZ`. Əlavə açar lazım deyil.
- **Oxuma:** pulsuz Microsoft neural səsi `az-AZ-BanuNeural` ([edge-tts](https://github.com/rany2/edge-tts) vasitəsilə). Açar və ödəniş lazım deyil, yalnız noutbukda internet olmalıdır. Azərbaycan hərflərini (ə, ğ, ı, ö, ü, ş, ç) düzgün oxuyur. Kişi səsi üçün `.env`-də `EDGE_VOICE=az-AZ-BabekNeural` yazın. Səs faylları `data/tts/`-də saxlanır, ona görə eyni addım ikinci dəfə dərhal oxunur. Operator səhifəsi açılan kimi addımların səsi əvvəlcədən hazırlanır.
- İnternet yoxdursa, brauzerin öz səsi işləyir (türk səsi; ə, x, q hərfləri oxunaqlı olsun deyə e, h, g kimi oxunur). Bu ehtiyat variantdır, keyfiyyəti aşağıdır.
- `AZURE_SPEECH_KEY` yazsanız Azure-un rəsmi API-si istifadə olunur (könüllü).

## Agentlər

| Agent | Fayl | Vəzifə |
| --- | --- | --- |
| Strukturlaşdırıcı | `app/agents.py` | Ustanın izahı → addımlar (dəyər uydurmur) |
| Boşluq agenti | `app/agents.py` | Çatışmayan, qeyri-dəqiq, unudulmuş addımlar → ustaya suallar, tamlıq % |
| Təhlükəsizlik agenti | `app/agents.py` | Risklər və fərdi mühafizə vasitələri |
| Yeniləmə agenti | `app/agents.py` | Ustanın cavabları → yeni versiya |
| Attestasiya agenti | `app/agents.py` | Təlimatdan test; keçməyən operatorun "İcra etdim" düymələri bağlı qalır |
| Q&A agenti | `app/agents.py` | Yalnız təlimata əsaslanan cavab; cavab yoxdursa sual ustaya gedir |

Bütün model çağırışları `app/llm.py`-dan keçir (Gemini, Claude və ya offline rejim). Hakatonda başqa AI agent platforması verilsə, yalnız `call_structured` funksiyasını dəyişin.

## Ustanın səhvlərinə qarşı qoruma

Usta səslə izah edərkən səhv edə bilər: düymənin yerini, rəngini və ya lampanı səhv deyə bilər. Sistem bunu iki yolla tutur:

1. **Foto yoxlama agenti.** Usta panelində hər addımın yanında 📷 düyməsi var. Usta avadanlığın fotosunu çəkir, agent isə addımın mətnini fotoya görə yoxlayır: rəng, yer (sağ/sol/arxa), yazılar, lampalar. Ziddiyyət tapsa, ustaya foto ilə birlikdə sual verir, məsələn "Fotoda START düyməsi arxa tərəfdədir, siz «sağdakı» dediniz". Ustanın cavabı addımın mətnini düzəldir. Foto operator səhifəsində də addımın yanında göstərilir. Gemini-nin pulsuz rejimi foto analizini dəstəkləyir. Offline demo rejimində foto analiz olunmur: düymə addımında ziddiyyət simulyasiya edilir.
2. **Operatorun "Avadanlığa uyğun gəlmir" bildirişi.** Hər addımda bu düymə var. Operator nəyin uyğun gəlmədiyini yazır və ya deyir, istəsə foto əlavə edir. Bildiriş ustaya sual kimi gedir, addım usta panelində qırmızı rənglə vurğulanır və neçə dəfə bildirildiyi göstərilir. Usta cavab verdikdə yeni versiya yaranır, test yenilənir və operatorlar yeni versiya üçün attestasiyadan yenidən keçir.

Hər iki agent canlı agent panelində görünür.

## Addım üçün şəkil və ya video (istəyə bağlı)

Usta panelində hər addımın altında **"📎 Şəkil və ya video əlavə et (istəyə bağlı)"** düyməsi var. Formatlar:
- **Şəkil:** JPG, PNG, WEBP, HEIC. HEIC üçün `pip install pillow-heif` lazımdır, iPhone isə adətən şəkli özü JPG kimi göndərir.
- **Video:** MP4, MOV, WEBM.

Hər addıma bir fayl əlavə olunur. Usta önbaxışa baxa, faylı dəyişə və ya silə bilər. Fayllar `data/media/`-də saxlanır, ən çoxu 200 MB (`MEDIA_MAX_MB`). Fayl əlavə etmək məcburi deyil: onsuz da təlimat yaradılır, təsdiqlənir və QR ilə açılır.

Operator səhifəsində faylı olan addımın altında **"Ustanın necə etdiyinə bax"** düyməsi görünür. Video yalnız bu düyməyə basanda oynayır, özü başlamır. MOV faylı Windows-da Chrome-da açılmaya bilər, ona görə MP4 daha etibarlıdır.

📷 düyməsi isə ayrıdır: o, foto yoxlama agenti üçündür.

Sıfırla düyməsi yüklənmiş şəkil və videoları da silir.

## Bilik bazası və ziddiyyətli təlimatlar (mentor rəyləri)

**Bilik bazası** (`/kb`): hər təlimat bir avadanlığa bağlıdır. Avadanlığın kodu, kateqoriyası (kompressor, nasos, pres...) və sexi/xətti olur. Usta panelində izahın üstündəki üç xanaya yazılır (kateqoriya boş qalsa, mətndən avtomatik tapılır). Səhifədə təlimatlar avadanlığa görə qruplaşdırılır. Kateqoriya, sex, status və usta üzrə filtr və axtarış var.

**Ziddiyyət agenti və supervayzer** (`/supervisor`): usta təlimatı təsdiqləyəndə, eyni avadanlıq kodu üçün başqa təsdiqlənmiş təlimat varsa, Ziddiyyət agenti ikisini tutuşdurur. Təlimat "Supervayzerdə" statusuna keçir. Supervayzer hesabatda fərqləri yan-yana görür: dəyərlər, addımlar, təhlükəsizlik və hər fərqin riski. Hər fərqdə düzgün variantı seçir:
- hamısı A olsa, köhnə təlimat qalır;
- hamısı B olsa, yenisi təsdiqlənir;
- qarışıq seçimdə ikisi birləşdirilir.

Operator yalnız seçilmiş təlimatı görür. Köhnə QR skan edilsə, yeni təlimata keçid göstərilir.

Nümunə məlumatlar: 7 təlimat və HP-200 presi üçün hazır ziddiyyət nümunəsi. Canlı göstərmək üçün usta panelində avadanlıq koduna `KMP-01` yazın, nümunə izahla təlimat yaradın və təsdiqləyin. Rəşad ustanın KMP-01 təlimatı ilə ziddiyyət tapılacaq.

## Xal sistemi və profillər

Usta panelinin yuxarısında ustanın adını yazın: xallar bu ada yazılır. Operatorun adı telefonda "Adınız" xanasından götürülür. **🏆 Reytinq və profillər** səhifəsi (`/team`) bunları göstərir:

- KPI-lar: təsdiqlənmiş təlimatlar, attestasiyadan keçənlər, ustasız cavablanan suallar, ustanın qənaət olunan vaxtı.
- Ustalar və operatorlar üzrə reytinq.
- Hər adamın profili: ustanın yaratdığı təlimatlar və onların faydası, operatorun keçdiyi təlimlər və test balları.

| Usta | Xal | Operator | Xal |
| --- | --- | --- | --- |
| Təlimat təsdiqləndi | +50 | Attestasiyadan keçdi | +30 |
| Agentin sualına cavab | +10 | Addım icra etdi | +2 |
| Foto ziddiyyəti / bildiriş həll edildi | +20 | Uyğunsuzluq bildirdi | +10 |
| Operatorun sualına cavab | +15 | Bildirişi təlimatı düzəltdi | +10 |
| Operator onun təlimatı ilə attestasiyadan keçdi | +5 | Sual verdi | +3 |
| Təlimat sualı ustasız cavablandırdı | +2 | | |

Xallar ayrıca saxlanılmır, təlimatların tarixçəsindən hər dəfə yenidən hesablanır. Profillər boş görünməsin deyə 3 ustanın 7 nümunə təlimatı və onların tarixçəsi əlavə olunub. Onu söndürmək üçün `.env`-də `DEMO_SEED=0` yazın.

## 🆘 Təcili kömək (operator)

Operator səhifəsində aşağıda həmişə görünən **🆘 Təcili kömək** düyməsi var. Açılan paneldə 3 seçim bu ardıcıllıqla durur:

1. **📞 Ustaya zəng et**: təlimatı yazan ustaya birbaşa zəng (ilk seçim).
2. **📞 Supervayzerə zəng et**: usta cavab vermirsə.
3. **✍ Təcili sual göndər**: zəng mümkün deyilsə (məs. sexdə səs-küy). Sual usta panelində ən yuxarıda qırmızı, səs və yanıb-sönmə ilə çıxır, canlı agentlər panelində görünür. Ustanın cavabı operatorun ekranına canlı gəlir və səslə oxunur. Cavab sual-cavab siyahısına da düşür və növbəti yeniləmədə təlimata əlavə olunur.

Zənglər adi `tel:` linkləridir. Nömrələri `.env` faylında yazın:

```
MASTER_PHONE=+994 50 123 45 67
SUPERVISOR_PHONE=+994 55 765 43 21
# SUPERVISOR_NAME=Növbə supervayzeri
```

Boş qalsa demo nömrələr göstərilir. "Sıfırla" bütün təcili sualları da təmizləyir.

## Demonu sıfırlamaq

Usta panelinin yuxarısındakı **🔄 Sıfırla** düyməsi əvvəl təsdiq soruşur. "Bəli, sıfırla" basıldıqdan sonra bütün təlimatlar, suallar, fotolar və operator fəaliyyəti silinir, sistem ilkin vəziyyətə qayıdır. Nümunə təlimatlar və profillər yenidən yüklənir, səs faylları da saxlanılır ki, növbəti demoda səs dərhal oxunsun.

## Demo ssenarisi (qısa)

1. Usta panelində "Nümunə izah" və ya 🎤 ilə danışın → "Təlimat yarat". Sağda agentlər bir-bir yanır.
2. Boşluq agentinin 2 sualına cavab verin (və ya "💡 Hamısına nümunə cavab" basın) → "Bütün cavabları göndər" və ya sualın altındakı "✔ Göndər və təlimatı yenilə". Tamlıq v1 → v2 artır, yeni hissələr yaşıl görünür.
3. "Təsdiqlə və QR yarat" → münsifə telefonla skan etdirin.
4. Telefonda: 🔊 "Hamısını səslə oxu" → Attestasiya (əvvəl bir səhv göstərin, sonra keçin) → addımları işarələyin.
5. Usta panelində START addımına 📷 ilə foto əlavə edin: foto agenti ziddiyyəti tutur.
6. Telefonda bir addımda "Avadanlığa uyğun gəlmir" basın: addım usta panelində qırmızı olur.
7. "Sual ver": biri təlimatdan cavablanır, biri cavabsızdır → usta panelində "OPERATORDAN" sualı görünür.
8. Usta operatorun sualına / bildirişinə cavab yazıb "✔ Göndər və təlimatı yenilə" basır → yeni versiya. Sonra "🏆 Reytinq və profillər" səhifəsində xalları və KPI-ları göstərin.
