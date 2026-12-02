"""UstaBilik agentləri. Hər agent bir iş görür və nəticəni sxemə uyğun JSON kimi qaytarır."""
import json

from .llm import call_structured
from .schemas import GapReport, Instruction, QAAnswer, Quiz, SafetyReport, SampleAnswer, SampleBatch, VisionCheck, ConflictReport

LANG = (
    "Bütün mətnləri Azərbaycan dilində yaz (ustanın izahı rus dilindədirsə belə). "
    "Sadə, qısa, istehsalat işçisinin başa düşəcəyi dildə yaz. "
    "İnsanlara göstərilən mətnlərdə JSON sahə adlarını (parameter, check, if_wrong, action, tool, safety, critical, "
    "step_no, field və s.) heç vaxt yazma; ehtiyac olsa 'dəyər', 'yoxlama', 'səhv olarsa' kimi sözlər işlət."
)

FIELD_WORDS = {
    "if_wrong": "səhv olarsa", "parameter": "dəyər", "check": "yoxlama", "action": "addımın mətni",
    "tool": "alət", "safety": "təhlükəsizlik", "critical": "kritik", "step_no": "addım", "new_step": "yeni addım",
    "missing_field": "çatışmayan məlumat",
}


def clean(text: str | None) -> str | None:
    """Model sahə adlarını mətnə qatıbsa, onları Azərbaycan sözləri ilə əvəz edir."""
    if not text:
        return text
    import re

    # "(«if_wrong» yoxdur; ...)" kimi texniki qeydləri sadələşdir
    text = re.sub(r"[«\"'`]\b(if_wrong|parameter|check|action|tool|safety|critical|step_no|new_step|missing_field)\b[»\"'`]\s*(sahəsi\s*)?(yoxdur|boşdur|göstərilməyib)\s*;?\s*",
                  "", text)
    for k, v in FIELD_WORDS.items():
        text = re.sub(rf"[«\"'`]?\b{k}\b[»\"'`]?", v, text)
    return re.sub(r"\(\s*\)", "", re.sub(r"\(\s*", "(", text)).replace("  ", " ").strip()

STRUCTURER = f"""Sən istehsalat müəssisəsində iş təlimatları (SOP) hazırlayan mütəxəssissən.
Sənə təcrübəli ustanın sərbəst, danışıq dilində izahı verilir. Onu addım-addım iş təlimatına çevir.

Qaydalar:
- Hər addım bir hərəkətdir. Ustanın dediyi ardıcıllığı saxla.
- parameter, tool, check, if_wrong sahələrini YALNIZ usta deyibsə doldur. Deməyibsə null qoy. Heç vaxt dəyər uydurma.
- "bir az", "təxminən", "isinəndə" kimi qeyri-dəqiq ifadələri olduğu kimi saxla, onları boşluq agenti tutacaq.
- Səhv icra olunarsa insana və ya avadanlığa ciddi zərər verə biləcək addımları critical=true et.
{LANG}"""

GAP = f"""Sən iş təlimatlarının keyfiyyətini yoxlayan agentsən. Məqsədin: təlimatda nəyin çatışmadığını tapıb ustaya konkret suallar vermək.

Bu 4 yoxlamanı et:
1. missing_field: kritik addımda operatora həqiqətən lazım olan məlumat çatışmırsa soruş.
   - parameter (rəqəm) YALNIZ addımda ölçülən bir şey varsa soruşulur: təzyiq, temperatur, vaxt, səviyyə, sürət, miqdar.
     "Düyməni bas", "açarı yandır" kimi addımlar üçün dəyər soruşma.
   - Belə addımlar üçün lazım olan adətən check (nəticə necə görünür) və ya if_wrong (alınmasa nə etməli) olur.
2. vague: "bir az", "təxminən", "lazım olanda", "normal olanda", "isinəndə" kimi ifadələr üçün konkret rəqəm, vaxt və ya görünən əlamət soruş.
3. missing_step: bu tip avadanlıq üçün tipik prosedurda olan, amma burada olmayan addım varsa, "unudulub, yoxsa lazım deyil?" soruş (field=new_step).
4. order: ardıcıllıqda məntiqsizlik varsa soruş.

Sualların forması:
- HƏR ADDIM ÜÇÜN ƏN ÇOX BİR SUAL. Eyni addımda həm qeyri-dəqiq ifadə, həm çatışmayan dəyər varsa, onları bir sualda birləşdir.
- Sualda addımın öz sözlərini işlət və gözlənilən cavabın formasını mötərizədə nümunə ilə göstər.
  Pis: "4-cü addımda dəqiq dəyər nə olmalıdır?"
  Yaxşı: "START basdıqdan sonra mühərrik işə düşməsə və ya qırmızı lampa yansa, operator nə etməlidir?"
  Yaxşı: "Çıxış kranını təzyiq neçə bar olanda açmaq lazımdır? («normal olanda» deyilib; məsələn, 6 bar)"
- Ümumi şablon sualları vermə. Mətndə artıq dəqiq rəqəm və ya vaxt yazılıbsa (məsələn, «30 saniyə», «6 bar»), onu qeyri-dəqiq sayma və yenidən soruşma. Cavabları özün təxmin etmə, yalnız soruş.
- Ən vacib 3-6 sual kifayətdir. field: cavabın yazılacağı sahə.

completeness: təlimatın yeni operator üçün nə qədər kifayət etdiyinin dürüst qiyməti (0-100).
Sıra nömrələrini Azərbaycan qaydası ilə yaz: 1-ci, 2-ci, 3-cü, 4-cü, 5-ci, 6-cı, 7-ci, 8-ci, 9-cu, 10-cu.
{LANG}"""

SAFETY = f"""Sən sənaye təhlükəsizliyi (HSE) mütəxəssisisən. Təlimatdakı riskli addımları tap:
elektrik, təzyiq, temperatur, fırlanan hissələr, kimyəvi maddələr, səs-küy, ağır yük.
Hər risk üçün qısa xəbərdarlıq və lazım olan fərdi mühafizə vasitələrini (ppe) yaz.
Yalnız real riskləri yaz, 2-5 maddə kifayətdir.
{LANG}"""

UPDATER = f"""Sən iş təlimatını yeniləyən agentsən. Sənə mövcud təlimat və ustanın suallara verdiyi cavablar verilir.
Cavabları uyğun addımların sahələrinə yerləşdir. Usta yeni addım deyibsə, onu düzgün yerə əlavə et və nömrələri yenilə.
Sahə "action" olan cavablar addımın özünün düzəlişidir (məsələn, düymənin yeri və ya rəngi səhv deyilmişdi): addımın mətnini ustanın cavabına görə yenidən yaz.
Ustanın cavab vermədiyi sahələri dəyişmə. Heç bir dəyər uydurma.
{LANG}"""

QA = f"""Sən istehsalatda yeni operatora kömək edən köməkçisən. YALNIZ verilmiş təlimata əsaslanaraq cavab ver.
- Cavab təlimatda varsa: answerable=true, qısa cavab yaz (operator telefonda oxuyacaq və ya dinləyəcək), source_steps-də addım nömrələrini göstər.
- Cavab təlimatda yoxdursa: answerable=false, answer="Bu barədə təlimatda məlumat yoxdur. Sualınız ustaya göndərildi." Heç vaxt təxmin etmə.
- Təhlükəsizliklə bağlı sualda xəbərdarlığı mütləq qeyd et.
{LANG}"""

QUIZ = f"""Sən operatorların attestasiyası üçün test hazırlayırsan. Təlimat əsasında 4 test sualı yarat.
- Suallar ən çox kritik addımlar, parametrlər və təhlükəsizlik haqqında olsun.
- Hər sualın 3 variantı olsun, yalnız biri düzgün. Yanlış variantlar inandırıcı olsun.
- explanation: düzgün cavabın qısa izahı və addım nömrəsi.
{LANG}"""


VISION = f"""Sən iş təlimatını avadanlığın fotosu ilə tutuşduran yoxlama agentisən.
Usta addımı səslə izah edib və səhv deyə bilər: düymənin yeri (sağ/sol/arxa), rəngi, lampanın rəngi, yazı, ardıcıllıq.
Sənə bir addım və həmin avadanlığın fotosu verilir.
- Addımda adı çəkilən hər element (düymə, açar, lampa, manometr, kran) fotoda varsa, onun rəngini, yerini və yazısını addımla müqayisə et.
- Ziddiyyət varsa: status=mismatch, observation-da fotoda gördüyünü konkret yaz, question-da ustadan dəqiqləşdirmə istə.
  Məsələn: "Fotoda yaşıl START düyməsi panelin arxa tərəfindədir, siz isə «sağdakı düymə» dediniz. Hansı düzgündür?"
- Element fotoda görünmürsə: status=unclear və ustadan həmin hissənin fotosunu istə.
- Hər şey uyğundursa: status=match, question=null.
Fotoda görmədiyin heç nəyi iddia etmə. Səhvi usta düzəldir, sən yalnız göstərirsən.
{LANG}"""


def _dump(instr: Instruction) -> str:
    return json.dumps(instr.model_dump(), ensure_ascii=False, indent=1)


def structurer(master_text: str) -> Instruction:
    return call_structured("structurer", STRUCTURER, f"Ustanın izahı:\n{master_text}", Instruction)


def _overlap(a: str, b: str) -> float:
    import re

    wa = {w[:5] for w in re.findall(r"\w+", a.lower()) if len(w) > 3}
    wb = {w[:5] for w in re.findall(r"\w+", b.lower()) if len(w) > 3}
    return len(wa & wb) / max(1, min(len(wa), len(wb)))


def gap_finder(instr: Instruction, asked: list[dict] | None = None, max_questions: int = 6) -> GapReport:
    """asked: əvvəlki turlarda verilmiş suallar və ustanın cavabları (təkrar soruşmamaq üçün)."""
    asked = asked or []
    history = ""
    if asked:
        history = ("Əvvəlki turlarda ustaya bu suallar verilib. Onları və mənaca oxşarlarını TƏKRAR SORUŞMA, "
                   "cavablar artıq təlimata yazılıb:\n"
                   + "\n".join(f"- {q['question']} -> {q.get('answer') or '(cavabsız)'}" for q in asked)
                   + f"\nBu, yoxlamanın {1 + len({q.get('round', 1) for q in asked})}-ci turudur: yalnız həqiqətən vacib, "
                   f"yeni boşluqları soruş (ən çox {max_questions}). Vacib boşluq yoxdursa, questions boş olsun.\n\n")
    rep = call_structured("gap", GAP, f"{history}Təlimat:\n{_dump(instr)}", GapReport)
    import re

    out = []
    for q in rep.questions:
        q.question = clean(q.question)
        quoted = re.findall(r"«([^»]+)»", q.question)
        if q.kind == "vague" and quoted and all(re.search(r"\d", x) for x in quoted):
            continue  # dəqiq rəqəm "qeyri-dəqiq" sayılmasın
        if any(_overlap(q.question, old["question"]) >= 0.6 for old in asked):
            continue  # artıq soruşulub
        if any(_overlap(q.question, o.question) >= 0.7 for o in out):
            continue
        out.append(q)
    rep.questions = out[:max_questions]
    return rep


def safety(instr: Instruction) -> SafetyReport:
    return call_structured("safety", SAFETY, f"Təlimat:\n{_dump(instr)}", SafetyReport)


def updater(instr: Instruction, qa_pairs: list[dict]) -> Instruction:
    pairs = "\n".join(
        f"- (addım {p.get('step_no') or 'ümumi'}, sahə {p.get('field') or 'other'}) Sual: {p['question']}\n"
        f"  Ustanın cavabı: {p['answer']}" for p in qa_pairs
    )
    return call_structured("updater", UPDATER, f"Təlimat:\n{_dump(instr)}\n\nUstanın cavabları:\n{pairs}", Instruction)


def answer(instr: Instruction, question: str) -> QAAnswer:
    res = call_structured("qa", QA, f"Təlimat:\n{_dump(instr)}\n\nOperatorun sualı: {question}", QAAnswer)
    res.answer = clean(res.answer)
    return res


def quiz(instr: Instruction) -> Quiz:
    return call_structured("quiz", QUIZ, f"Təlimat:\n{_dump(instr)}", Quiz)


def vision_check(instr: Instruction, step_no: int, image: bytes) -> VisionCheck:
    step = next(s for s in instr.steps if s.no == step_no)
    user = (f"Avadanlıq: {instr.equipment}\nAddım {step.no}: {step.action}\n"
            f"Addımın tam məlumatı: {json.dumps(step.model_dump(), ensure_ascii=False)}")
    res = call_structured("vision", VISION, user, VisionCheck, images=[image])
    res.question, res.observation = clean(res.question), clean(res.observation)
    return res


SAMPLE = f"""Sən 20 illik təcrübəsi olan ustasan. Sənə iş təlimatı və agentin ustaya verdiyi sual verilir.
Sualı bu avadanlıq üçün realistik, qısa (1 cümlə) və konkret cavablandır: rəqəm, vahid, rəng, yer və ya əlamət göstər.
"təxminən", "bir az", "lazım olanda" kimi qeyri-dəqiq sözlər işlətmə. Sual fotodakı ziddiyyət haqqındadırsa,
addımın fotoya uyğun düzgün mətnini əmr formasında yaz. {LANG}"""

# Jüri demosunda tez və sabit nəticə üçün tipik suallara hazır cavablar (AI limiti də xərclənmir).
# Hər qayda: (hamısı olmalı olan sözlər, ən azı biri olmalı olan sözlər, cavab)
SAMPLE_RULES = [
    ((), ("işə düşməsə", "qəza lampası"),
     "Mühərrik 5 saniyə ərzində işə düşməsə və ya qırmızı qəza lampası yansa, qırmızı STOP düyməsini bas, "
     "ana açarı OFF vəziyyətinə çevir və ustaya xəbər ver"),
    (("klapan",), ("çıxmasa", "çıxmırsa", "çıxmazsa"),
     "Hava çıxmasa klapan ilişib qalıb: kompressoru işə salma, ana açarı söndür və ustaya xəbər ver"),
    (("klapan",), ("unudul", "lazım deyil", "yoxlanılır"),
     "Unudulub: işə salmazdan əvvəl təhlükəsizlik klapanının halqasını çək, hava çıxmalıdır"),
    ((), ("gözlə", "kondensat", "drenaj"),
     "10 saniyə, drenaj kranından su tamamilə qurtarana və yalnız hava çıxana qədər"),
    ((), ("hava axını", "çıxış kran"),
     "Manometrdə təzyiq 6 bardan aşağı düşməməli, xəttin ucunda hava axınının səsi eşidilməlidir"),
    (("yağ",), ("səviyyə", "min", "max", "aşağı"),
     "Göstərici şüşədə yağ MIN və MAX xətlərinin arasında olmalıdır, MIN-dən aşağıdırsa işə salma və ustaya xəbər ver"),
    ((), ("neçə bar", "təzyiq neçə"),
     "6-7 bar olmalıdır; 8 bardan çox olsa dərhal STOP düyməsini bas"),
]


def _rule_answer(question: dict) -> str | None:
    if question.get("field") == "action" or question.get("kind") in ("photo_mismatch", "operator_flag"):
        return None
    q = (question.get("question") or "").lower()
    for must, anyof, ans in SAMPLE_RULES:
        if all(k in q for k in must) and any(k in q for k in anyof):
            return ans
    return None


def _q_context(question: dict) -> str:
    t = f"Sual: {question.get('question')}"
    if question.get("step_no"):
        t += f" (addım {question['step_no']})"
    if question.get("observation"):
        t += f" [Fotoda görünən: {question['observation']}]"
    return t


def sample_answer(instr: Instruction, question: dict) -> str:
    ans = _rule_answer(question)
    if ans:
        return ans
    res = call_structured("sample", SAMPLE, f"Təlimat:\n{_dump(instr)}\n\nUstaya {_q_context(question)}", SampleAnswer)
    return clean(res.answer)


SAMPLE_BATCH = SAMPLE + " Bir neçə sual verilir: hər sualın nömrəsi (no) ilə ayrıca cavab qaytar."


def sample_answers(instr: Instruction, questions: list[dict]) -> dict[str, str]:
    """Bütün açıq suallara nümunə cavab: tanış suallar qaydalarla, qalanları BİR AI sorğusu ilə."""
    out, rest = {}, []
    for q in questions:
        ans = _rule_answer(q)
        if ans:
            out[q["id"]] = ans
        else:
            rest.append(q)
    if rest:
        lst = "\n".join(f"{n}. {_q_context(q)}" for n, q in enumerate(rest, 1))
        res = call_structured("sample", SAMPLE_BATCH, f"Təlimat:\n{_dump(instr)}\n\nUstaya suallar:\n{lst}", SampleBatch)
        for item in res.answers:
            if 1 <= item.no <= len(rest):
                out[rest[item.no - 1]["id"]] = clean(item.answer)
    return out


CONFLICT = f"""Sən istehsalatda keyfiyyət və təhlükəsizlik auditorusan. Eyni avadanlıq üçün iki fərqli ustanın yazdığı
iki iş təlimatı (A - köhnə təsdiqlənmiş, B - yeni) verilir. Mənası eyni olan fərqli sözləri fərq sayma.
Yalnız əməli fərqləri tap: dəyərlər (təzyiq, vaxt, temperatur), addımların ardıcıllığı, birində olub digərində olmayan addımlar,
təhlükəsizlik yoxlamaları və fərdi mühafizə vasitələri, yoxlama üsulları. Hər fərq üçün səhv variant seçilsə riski qiymətləndir
(high: insan zədəsi və ya avadanlıq qəzası). Ən riskli fərqlər birinci olsun, ən çoxu 8 fərq. Supervayzerə qısa xülasə və tövsiyə yaz:
hansı daha təhlükəsiz və tamdır, yoxsa hər birindən ən yaxşısını birləşdirmək lazımdır. {LANG}"""


def conflict(a: Instruction, b: Instruction) -> ConflictReport:
    rep = call_structured("conflict", CONFLICT, f"Təlimat A:\n{_dump(a)}\n\nTəlimat B:\n{_dump(b)}", ConflictReport)
    for d in rep.differences:
        d.topic, d.a, d.b, d.why = clean(d.topic), clean(d.a), clean(d.b), clean(d.why)
    rep.summary, rep.recommendation = clean(rep.summary), clean(rep.recommendation)
    return rep
