"""Jüri demosu üçün nümunə təlimatlar: bilik bazası, reytinq və supervayzer səhifəsi boş görünməsin.
Hamısı adi təlimat qeydləridir (açmaq, operator kimi skan etmək, test vermək olur). DEMO_SEED=0 ilə söndürülür."""
import time

DAY = 86400
R, E, S = "Rəşad Məmmədov", "Elçin Quliyev", "Sevda Kərimova"


def st(no, action, parameter=None, check=None, if_wrong=None, critical=False, safety=None, tool=None):
    return {"no": no, "action": action, "parameter": parameter, "tool": tool, "check": check,
            "if_wrong": if_wrong, "critical": critical, "safety": safety}


INSTR = {
    "s-kmp01": dict(
        title="Kompressorun işə salınması", equipment="Vintli kompressor", ppe=["Qoruyucu eynək", "Qulaqcıq"],
        purpose="Növbənin əvvəlində kompressoru təhlükəsiz işə salmaq.",
        steps=[st(1, "Yağ səviyyəsini yoxla", check="Göstərici şüşədə yağ MIN və MAX arasındadır", critical=True,
                  if_wrong="MIN-dən aşağıdırsa işə salma, ustaya xəbər ver"),
               st(2, "Drenaj kranını aç, kondensatı burax, sonra bağla", parameter="30 saniyə, su qurtarana qədər"),
               st(3, "Ana açarı ON vəziyyətinə çevir", check="Paneldə yaşıl READY lampası yanır", critical=True),
               st(4, "Yaşıl START düyməsini bas", check="Mühərrik 5 saniyə ərzində işə düşür", critical=True,
                  if_wrong="İşə düşməsə STOP bas və ustaya xəbər ver"),
               st(5, "Manometrə bax, sonra çıxış kranını yavaş-yavaş aç", parameter="7-8 bar", critical=True,
                  if_wrong="9 bardan çox olarsa dərhal STOP bas")],
        warnings=["Kompressor işləyərkən qoruyucu örtüyü açmaq qadağandır."]),
    "s-nas01": dict(
        title="Nasos stansiyasının işə salınması", equipment="Mərkəzdənqaçma nasosu", ppe=["Əlcək"],
        purpose="Su təchizatı nasosunu kavitasiyasız işə salmaq.",
        steps=[st(1, "Sorma xəttindəki siyirtməni tam aç", critical=True, check="Siyirtmənin qolu boru boyunca durur"),
               st(2, "Nasosu su ilə doldur, hava kranından hava çıxar", check="Kranda havasız su axır", critical=True),
               st(3, "Vurma xəttindəki siyirtməni bağlı saxla və START bas"),
               st(4, "Vurma siyirtməsini yavaş-yavaş aç", parameter="Təzyiq 4-5 bar", critical=True,
                  if_wrong="Gurultu və ya titrəmə olarsa dərhal dayandır")],
        warnings=[]),
    "s-cnc01": dict(
        title="CNC dəzgahında alətin dəyişdirilməsi", equipment="CNC freze dəzgahı", ppe=["Qoruyucu eynək", "Əlcək"],
        purpose="Kəsici aləti təhlükəsiz dəyişmək və alət ofsetini yeniləmək.",
        steps=[st(1, "Proqramı dayandır və şpindeli söndür", check="Şpindel tam dayanıb", critical=True),
               st(2, "Qapını aç, alət tutucunu çıxar", tool="Alət açarı"),
               st(3, "Yeni aləti yerləşdir və bərkit", parameter="Bərkitmə momenti 25 N·m", critical=True),
               st(4, "Alət uzunluğunu ölç və ofset cədvəlinə yaz", tool="Alət ölçən sensor", critical=True,
                  check="Ofset köhnə dəyərdən 0,5 mm-dən çox fərqlənmir")],
        warnings=[]),
    "s-qay01": dict(
        title="Qaynaq aparatının hazırlanması", equipment="MIG qaynaq aparatı", ppe=["Qaynaq maskası", "Əlcək", "Önlük"],
        purpose="Qaynaqdan əvvəl aparatı və qazı yoxlamaq.",
        steps=[st(1, "Torpaqlama sıxacını detala bərkit", critical=True, check="Sıxac təmiz metala oturub"),
               st(2, "Qaz balonunun ventilini aç", parameter="Qaz axını 12-15 l/dəq", critical=True),
               st(3, "Məftilin sürətini və gərginliyi qur", parameter="Məftil 6 m/dəq, 20 V"),
               st(4, "Sınaq tikişi çək", check="Tikiş bərabərdir, sıçrayış azdır")],
        warnings=["Yanında yanar material olmamalıdır."]),
    "s-kon01": dict(
        title="Konveyer lentinin gərginliyinin tənzimlənməsi", equipment="Lentli konveyer", ppe=["Əlcək"],
        purpose="Lentin sürüşməsinin və kənara qaçmasının qarşısını almaq.",
        steps=[st(1, "Konveyeri söndür və açarı bloklayıcı ilə kilidlə", critical=True,
                  safety="Kilidləmədən lentə toxunmaq qadağandır"),
               st(2, "Hər iki tərəfdə gərginlik boltlarını bərabər fırlat", tool="17 açar", parameter="Hər dəfə yarım dövr"),
               st(3, "Lentin ortasından basaraq əyilməni ölç", parameter="1 metrdə 10-15 mm", critical=True),
               st(4, "Kilidi çıxar, boş işə sal və lentin mərkəzdə getdiyini yoxla", check="Lent kənara qaçmır")],
        warnings=[]),
    # --- ziddiyyət cütü: eyni pres, iki fərqli usta
    "s-pres-a": dict(
        title="Hidravlik presin işə salınması", equipment="Hidravlik pres HP-200", ppe=["Əlcək", "Qoruyucu eynək"],
        purpose="Ştamplama presini növbənin əvvəlində işə salmaq.",
        steps=[st(1, "Hidravlik yağın səviyyəsini yoxla", check="Səviyyə göstəricinin yaşıl zonasındadır", critical=True),
               st(2, "Nasosu işə sal və 2 dəqiqə boş işlət", parameter="2 dəqiqə"),
               st(3, "İş təzyiqini qur", parameter="180 bar", critical=True),
               st(4, "İki əlli idarəetmə ilə sınaq vuruşu et", check="Zərbə tam və səssizdir", critical=True)],
        warnings=[]),
    "s-pres-b": dict(
        title="Hidravlik presin işə salınması", equipment="Hidravlik pres HP-200", ppe=["Əlcək", "Qoruyucu eynək", "Qulaqcıq"],
        purpose="Ştamplama presini növbənin əvvəlində təhlükəsiz işə salmaq.",
        steps=[st(1, "İşıq pərdəsini yoxla: əli pərdəyə sal, pres hərəkət etməməlidir", critical=True,
                  check="Pərdə kəsiləndə qırmızı lampa yanır", if_wrong="Pres hərəkət edərsə işə salma, ustaya xəbər ver"),
               st(2, "Hidravlik yağın səviyyəsini yoxla", check="Səviyyə göstəricinin yaşıl zonasındadır", critical=True),
               st(3, "Nasosu işə sal və 5 dəqiqə boş işlət", parameter="5 dəqiqə, yağ 30 °C-yə çatana qədər"),
               st(4, "İş təzyiqini qur", parameter="160 bar", critical=True, if_wrong="200 bardan yuxarı qalxarsa STOP bas"),
               st(5, "İki əlli idarəetmə ilə sınaq vuruşu et", check="Zərbə tam və səssizdir", critical=True)],
        warnings=[]),
}

META = {
    "s-kmp01": (R, "KMP-01", "Kompressor", "Sex 2 · Kompressor stansiyası", 40),
    "s-nas01": (R, "NS-03", "Nasos", "Sex 1 · Su təchizatı", 28),
    "s-cnc01": (R, "CNC-07", "Dəzgah", "Sex 3 · Mexaniki emal", 15),
    "s-qay01": (E, "QA-12", "Qaynaq", "Sex 3 · Qaynaq xətti", 21),
    "s-kon01": (E, "KN-02", "Konveyer", "Sex 1 · Qablaşdırma xətti", 9),
    "s-pres-a": (E, "HP-200", "Pres", "Sex 4 · Ştamplama", 20),
    "s-pres-b": (S, "HP-200", "Pres", "Sex 4 · Ştamplama", 1),
}

# kim hansı təlimatla öyrənib: (operator, test balı); 100 = keçib
TRAINED = {
    "s-kmp01": [("Nihad Əliyev", 100), ("Aysel Hüseynova", 100), ("Tural Rzayev", 100)],
    "s-nas01": [("Nihad Əliyev", 100), ("Kamran Səfərov", 100)],
    "s-cnc01": [("Aysel Hüseynova", 100), ("Tural Rzayev", 75), ("Tural Rzayev", 100)],
    "s-qay01": [("Kamran Səfərov", 100), ("Nihad Əliyev", 100)],
    "s-kon01": [("Aysel Hüseynova", 100)],
    "s-pres-a": [("Tural Rzayev", 100), ("Leyla Nəbiyeva", 50), ("Leyla Nəbiyeva", 100)],
    "s-pres-b": [],
}
GAP_ANSWERS = {"s-kmp01": 4, "s-nas01": 3, "s-cnc01": 5, "s-qay01": 2, "s-kon01": 3, "s-pres-a": 3, "s-pres-b": 4}
FIXES = {"s-kmp01": 1, "s-nas01": 1, "s-cnc01": 2, "s-kon01": 1, "s-pres-a": 0, "s-pres-b": 1}
AUTO = {"s-kmp01": 9, "s-nas01": 6, "s-cnc01": 11, "s-qay01": 4, "s-kon01": 3, "s-pres-a": 5}
FLAGS = {"s-cnc01": "Tural Rzayev", "s-kon01": "Aysel Hüseynova"}

PRES_CONFLICT = {
    "summary": "Eyni pres (HP-200) üçün iki usta fərqli iş təzyiqi, isinmə vaxtı və təhlükəsizlik yoxlaması verib.",
    "recommended": "merge",
    "recommendation": "B-dəki işıq pərdəsi yoxlaması və 200 bar həddi saxlanmalıdır. İş təzyiqi (160 və ya 180 bar) "
                      "detalın növündən asılıdır, supervayzer pasporta görə seçməlidir.",
    "differences": [
        {"aspect": "missing_step", "topic": "İşıq pərdəsinin yoxlanması", "a": "Yoxdur",
         "b": "Əli pərdəyə sal, pres hərəkət etməməlidir", "a_step": None, "b_step": 1, "risk": "high",
         "why": "Pərdə yoxlanmasa, operatorun əli presin altında qala bilər."},
        {"aspect": "value", "topic": "İş təzyiqi", "a": "180 bar", "b": "160 bar; 200 bardan yuxarı STOP",
         "a_step": 3, "b_step": 4, "risk": "high", "why": "Səhv təzyiq ştampı və detalı zədələyə bilər."},
        {"aspect": "value", "topic": "Boş işlətmə vaxtı", "a": "2 dəqiqə", "b": "5 dəqiqə, yağ 30 °C-yə çatana qədər",
         "a_step": 2, "b_step": 3, "risk": "medium", "why": "Soyuq yağla işləmək nasosu tez yeyir."},
        {"aspect": "safety", "topic": "Fərdi mühafizə vasitələri", "a": "Əlcək, Qoruyucu eynək",
         "b": "Əlcək, Qoruyucu eynək, Qulaqcıq", "a_step": None, "b_step": None, "risk": "low",
         "why": "Pres zərbəsinin səsi 85 dB-dən yüksəkdir."},
    ],
}


def records() -> dict[str, dict]:
    now = time.time()
    out = {}
    for rid, ins in INSTR.items():
        author, code, cat, ws, days = META[rid]
        t0 = now - days * DAY
        steps = len(ins["steps"])
        qs = [{"id": f"{rid}-g{i}", "round": 1, "step_no": None, "kind": "missing_field", "field": "other",
               "question": "…", "answer": "…", "applied": True, "source": "gap", "answered_by": author,
               "answered_at": t0 + 600} for i in range(GAP_ANSWERS.get(rid, 0))]
        qs += [{"id": f"{rid}-v{i}", "step_no": None, "kind": "photo_mismatch", "field": "action", "question": "…",
                "answer": "…", "applied": True, "source": "vision", "answered_by": author, "answered_at": t0 + 900}
               for i in range(FIXES.get(rid, 0))]
        logs = []
        for i, (op, score) in enumerate(TRAINED.get(rid, [])):
            t = t0 + (i + 1) * DAY / 2
            logs += [{"t": t, "operator": op, "type": "view"},
                     {"t": t + 60, "operator": op, "type": "quiz", "score": score, "passed": score == 100, "version": 2}]
            if score == 100:
                logs += [{"t": t + 300 + s * 60, "operator": op, "type": "step", "step_no": s + 1} for s in range(steps)]
        trained = [o for o, _ in TRAINED.get(rid, [])] or ["Operator"]
        logs += [{"t": t0 + 2 * DAY + i * 600, "operator": trained[i % len(trained)], "type": "ask", "q": "…",
                  "answerable": True} for i in range(AUTO.get(rid, 0))]
        if rid in FLAGS:
            logs.append({"t": t0 + DAY, "operator": FLAGS[rid], "type": "flag", "step_no": 2})
        rec = {"id": rid, "seed": True, "master_text": "(nümunə təlimat)", "version": 2 + FIXES.get(rid, 0),
               "status": "approved", "instruction": ins, "completeness": 94, "questions": qs,
               "history": [{"version": 1, "completeness": 60}, {"version": 2 + FIXES.get(rid, 0), "completeness": 94}],
               "quiz": None, "logs": logs, "photos": [], "flags": [], "created": t0, "approved_at": t0 + 1200,
               "author": author, "equipment": {"code": code, "category": cat, "workshop": ws, "name": ins["equipment"]}}
        out[rid] = rec
    b = out["s-pres-b"]
    b["status"] = "review"
    b.pop("approved_at")
    b["conflict"] = {"with": "s-pres-a", "status": "pending", "created": b["created"] + 1300, "report": PRES_CONFLICT}
    return out
