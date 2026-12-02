"""İnternetsiz demo rejimi (LLM_MODE=mock).

AI olmadan, sadə qaydalarla işləyir: ustanın mətnini cümlələrə və addımlara bölür, rəqəmləri (bar, °C, saniyə),
yoxlamaları ("... yanacaq", "... olmalıdır") və səhv hallarını ("... olsa / olarsa") ayırır.
Real AI qədər ağıllı deyil, amma girişdən asılı işləyir: tam yazılmış mətn az sual alır.
"""
import re
import time
from typing import Type

from pydantic import BaseModel

from .schemas import (
    GapQuestion,
    GapReport,
    Instruction,
    QAAnswer,
    Quiz,
    QuizQuestion,
    SafetyItem,
    SafetyReport,
    Step,
)

DEMO_TEXT = (
    "Kompressorun işə salınması. Əvvəlcə qoruyucu eynək və qulaqcıq tax. "
    "Yağ səviyyəsini yoxla, göstərici şüşədə yağ MIN və MAX xəttinin arasında olmalıdır. "
    "Təhlükəsizlik klapanının halqasını çək, hava çıxmalıdır. "
    "Sonra ana açarı ON vəziyyətinə çevir, paneldə yaşıl READY lampası yanacaq. "
    "Drenaj kranını aç və bir az gözlə ki, kondensat çıxsın, sonra kranı bağla. "
    "Yaşıl START düyməsini bas, mühərrik işə düşəcək. "
    "Manometrə bax, təzyiq 6-7 bara qalxmalıdır, sonra çıxış kranını yavaş-yavaş aç. "
    "Təzyiq 8 bardan çox olarsa və ya qəribə səs gəlsə, qırmızı STOP düyməsini bas və ustaya xəbər ver."
)

VAGUE = ["bir az", "təxminən", "lazım olanda", "isinəndə", "normal olanda", "qəribə"]


UNITS = r"(bar|atm|°\s?C|dərəcə|saniyə|san\b|dəqiqə|dəq\b|saat|%|faiz|litr|l\b|kq|kg|mm|sm|rpm|dövr|volt|V\b|amper|A\b|MPa|kPa)"
NUM_RE = re.compile(r"[^,;.]*?\d+(?:[.,]\d+)?(?:\s*[-–]\s*\d+(?:[.,]\d+)?)?\s*" + UNITS + r"[^,;.]*", re.I)
CHECK_RE = re.compile(r"(acaq|əcək|malıdır|məlidir|görünür|görünməlidir|yanır|yanmalıdır|səslənir|işə düşür|dayanır)\b", re.I)
IFWRONG_RE = re.compile(r"\b(əgər|əks halda|yoxsa)\b|(olsa|olarsa|düşməsə|yanmasa|alınmasa|sa|sə)\b", re.I)
SAFETY_RE = re.compile(r"\b(diqqət|təhlükə(?!siz)|ehtiyatlı|qadağandır|toxunma)", re.I)
LEAD_RE = re.compile(r"^\s*(\d+[.)]\s*|addım\s*\d+\s*[:.-]\s*|[-•*]\s*|sonra\s+|daha sonra\s+|ardınca\s+|əvvəlcə\s+|ilk olaraq\s+|sonda\s+|nəhayət\s+)+", re.I)
PPE_WORDS = {"əlcək": "Qoruyucu əlcək", "eynək": "Qoruyucu eynək", "qulaqcıq": "Qulaqcıq", "dəbilqə": "Dəbilqə",
             "maska": "Maska", "respirator": "Respirator", "xüsusi geyim": "Xüsusi geyim", "ayaqqabı": "Qoruyucu ayaqqabı"}
EQUIPMENT = ["kompressor", "nasos", "qazan", "generator", "dəzgah", "konveyer", "soba", "mikser", "pres", "reaktor",
             "turbin", "kran", "ekstruder", "qaynaq", "transformator", "mühərrik", "dəyirman", "sobası"]
CRITICAL = ["təzyiq", "elektrik", "açar", "start", "yağ", "temperatur", "klapan", "kimyəvi", "qəza", "söndür",
            "yüksək gərginlik", "qaz", "buxar", "fırlan"]
LABELS = {"dəyər": "parameter", "parametr": "parameter", "yoxlama": "check", "yoxla": "check", "nəticə": "check",
          "səhv olarsa": "if_wrong", "problem olarsa": "if_wrong", "alınmasa": "if_wrong", "diqqət": "safety",
          "təhlükəsizlik": "safety", "alət": "tool"}


def _cap(t: str) -> str:
    t = t.strip(" ,;:-")
    if not t:
        return t
    first = "İ" if t[0] == "i" else t[0].upper()
    return first + t[1:]


def _is_if_wrong(clause: str) -> bool:
    c = clause.lower()
    return bool(re.search(r"\b(əgər|əks halda)\b", c)) or bool(
        re.search(r"\b(olsa|olarsa|olmasa|olmazsa|\w+(?:ma|mə)(?:sa|sə)|\w+(?:ar|ər|ır|ir|ur|ür)(?:sa|sə))\b", c))


def _parse(text: str) -> Instruction:
    """Ustanın sərbəst mətnini addımlara bölür (AI olmadan)."""
    lines = [l.strip() for l in text.strip().splitlines() if l.strip()]
    title = None
    if len(lines) > 1 and len(lines[0]) < 70 and not lines[0].rstrip().endswith(".") and not re.match(r"^\d", lines[0]):
        title = lines.pop(0).strip(" :")
    body = "\n".join(lines)
    if not title:
        # "Kompressorun işə salınması. ..." kimi ad cümləsi başlıqdır, addım deyil
        m = re.match(r"^\s*([^.,!?\n]{3,60}?(?:ması|məsi))[.:]\s+", body, re.I)
        if m:
            title = m.group(1).strip()
            body = body[m.end():]
    numbered = len(re.findall(r"(?m)^\s*(\d+[.)]|addım\s*\d+)", body, re.I)) >= 2
    if numbered:
        chunks = re.split(r"(?m)^\s*(?=\d+[.)]\s|addım\s*\d+)", body, flags=re.I)
    else:
        chunks = re.split(r"(?<=[.!?])\s+|\n+", body)
    steps: list[Step] = []
    ppe: list[str] = []
    warnings: list[str] = []
    for chunk in chunks:
        chunk = chunk.strip()
        if not chunk:
            continue
        low = chunk.lower()
        for k, v in PPE_WORDS.items():
            if k in low and v not in ppe:
                ppe.append(v)
        fields = {"parameter": None, "check": None, "if_wrong": None, "safety": None, "tool": None}
        action_parts: list[str] = []
        # etiketli sətirlər: "Dəyər: 6 bar", "Yoxlama: ..." və s.
        def add(key: str, val: str):
            fields[key] = (fields[key] + "; " + val) if fields[key] else _cap(val)

        for line in chunk.splitlines():
            for sent in re.split(r"(?<=[.!?])\s+", LEAD_RE.sub("", line).strip()):
                sent = LEAD_RE.sub("", sent).strip().rstrip(".!")
                if not sent:
                    continue
                m = re.match(r"^([\wəöüğıçşƏÖÜĞIÇŞ ]{3,20}):\s*(.+)$", sent)
                if m and m.group(1).strip().lower() in LABELS:
                    add(LABELS[m.group(1).strip().lower()], m.group(2))
                    continue
                in_if_wrong = False
                for clause in re.split(r",\s*|;\s*|\s+və sonra\s+", sent):
                    cl = clause.strip()
                    if not cl:
                        continue
                    if SAFETY_RE.search(cl):
                        add("safety", cl)
                    elif in_if_wrong or _is_if_wrong(cl):
                        # "... olarsa, nasosu dərhal söndür": hər iki hissə səhv halına aiddir
                        if in_if_wrong:
                            fields["if_wrong"] += ", " + cl
                        else:
                            add("if_wrong", cl)
                        in_if_wrong = True
                    elif NUM_RE.search(cl) and CHECK_RE.search(cl) and action_parts:
                        add("parameter", cl)
                    elif CHECK_RE.search(cl) and action_parts:
                        add("check", cl)
                    else:
                        action_parts.append(cl)
        if not action_parts:
            # bu cümlə əvvəlki addıma aiddir (məs. "Səs qəribə olsa dərhal söndür")
            if steps:
                prev = steps[-1]
                for key in ("if_wrong", "check", "safety", "parameter", "tool"):
                    if fields[key] and not getattr(prev, key):
                        setattr(prev, key, fields[key])
                    elif fields[key]:
                        setattr(prev, key, getattr(prev, key) + "; " + fields[key])
            elif fields["safety"]:
                warnings.append(fields["safety"])
            continue
        action = _cap(", ".join(action_parts))
        if not fields["parameter"]:
            nums = [m.group(0).strip() for m in NUM_RE.finditer(action + ". " + (fields["check"] or ""))]
            if nums:
                fields["parameter"] = _cap("; ".join(nums))
        if fields["safety"] and not action_parts:
            warnings.append(fields["safety"])
        steps.append(Step(no=len(steps) + 1, action=action, critical=any(k in low for k in CRITICAL), **fields))
    eq = next((e for e in EQUIPMENT if e in (title or "").lower()), None) or next(
        (e for e in EQUIPMENT if e in text.lower()), None)
    equipment = _cap(eq) if eq else "Avadanlıq"
    if not title:
        title = f"{equipment}: iş təlimatı"
    if not steps:
        steps = [Step(no=1, action=_cap(text.strip()[:200]), critical=False)]
    return Instruction(title=title, equipment=equipment, purpose=f"{title} üzrə addım-addım iş qaydası.",
                       steps=steps, ppe=ppe, warnings=warnings)


def ordinal(n: int) -> str:
    """Azərbaycan sıra şəkilçisi: 1-ci, 3-cü, 6-cı, 9-cu, 10-cu, 40-cı."""
    units = {1: "ci", 2: "ci", 3: "cü", 4: "cü", 5: "ci", 6: "cı", 7: "ci", 8: "ci", 9: "cu"}
    tens = {1: "cu", 2: "ci", 3: "cu", 4: "cı", 5: "ci", 6: "cı", 7: "ci", 8: "ci", 9: "cı"}
    suf = units[n % 10] if n % 10 else tens.get((n // 10) % 10, "cü")
    return f"{n}-{suf}"


# (açar sözlər, sahə, sual). Hər addıma ən çox bir sual; dəyər yalnız ölçülən addımlarda soruşulur.
RULES = [
    (["təzyiq", "manometr"], "parameter",
     "{o} addımda təzyiq neçə bar olmalıdır{vague}? (məsələn, 6 bar)"),
    (["temperatur", "isin", "soyu"], "parameter",
     "{o} addımda temperatur neçə dərəcə olmalıdır{vague}? (məsələn, 40 °C)"),
    (["gözlə"], "parameter",
     "{o} addımda neçə saniyə gözləmək lazımdır, yoxsa hansı əlamətə qədər{vague}? (məsələn, kranda su qalmayana qədər)"),
    (["yağ", "səviyyə"], "check",
     "Yağ səviyyəsinin normal olduğunu operator necə bilsin? (məsələn, göstərici şüşədə MIN və MAX arası)"),
    (["start", "düymə", "işə sal"], "if_wrong",
     "{o} addımdan sonra avadanlıq işə düşməsə və ya qəza lampası yansa, operator nə etməlidir?"),
]


def _vague(text: str) -> str:
    for v in VAGUE:
        if v in text.lower():
            return v
    return ""


def _gap(instr: Instruction) -> GapReport:
    qs: list[GapQuestion] = []
    for s in instr.steps:
        text = s.action.lower()
        vague = _vague(" ".join(filter(None, [s.action, s.check])))
        for keys, field, tpl in RULES:
            if any(k in text for k in keys) and not getattr(s, field):
                note = f" («{vague}» deyilib)" if vague and field == "parameter" else ""
                qs.append(GapQuestion(step_no=s.no, kind="vague" if note else "missing_field", field=field,
                                      question=tpl.format(o=ordinal(s.no), vague=note)))
                break
        else:
            if vague and not s.parameter:
                qs.append(GapQuestion(step_no=s.no, kind="vague", field="parameter",
                                      question=f"{ordinal(s.no)} addımda «{vague}» deyilib. Konkret neçə, nə qədər və ya hansı əlamət?"))
            elif s.critical and not s.check and not s.parameter:
                qs.append(GapQuestion(step_no=s.no, kind="missing_field", field="check",
                                      question=f"{ordinal(s.no)} addımın («{s.action}») düzgün alındığını operator nədən bilsin?"))
    has_valve = any("klapan" in s.action.lower() for s in instr.steps)
    valve_declined = any("klapan" in w.lower() for w in instr.warnings)
    is_compressor = "kompressor" in (instr.equipment + instr.title).lower()
    if is_compressor and not has_valve and not valve_declined:
        qs.append(GapQuestion(step_no=None, kind="missing_step", field="new_step",
                              question="Tipik prosedurda işə salmazdan əvvəl təhlükəsizlik klapanı yoxlanılır. Bu addım unudulub, yoxsa lazım deyil?"))
    completeness = max(40, 100 - 10 * len(qs)) if qs else 96
    return GapReport(completeness=completeness, questions=qs[:6])


def _safety(instr: Instruction) -> SafetyReport:
    rules = [
        (["açar", "elektrik"], "Elektrik paneli ilə işləyərkən əllər quru olmalıdır.", ["Dielektrik əlcək"]),
        (["təzyiq", "manometr", "kran"], "Təzyiq altında olan xətləri açmazdan əvvəl üzünüzü kranın istiqamətindən kənarda saxlayın.", ["Qoruyucu eynək"]),
        (["mühərrik", "start"], "Mühərrik işləyərkən fırlanan hissələrə yaxınlaşmayın.", ["Qulaqcıq"]),
    ]
    items = []
    for keys, warning, ppe in rules:
        step = next((s.no for s in instr.steps if any(k in s.action.lower() for k in keys)), None)
        if step:
            items.append(SafetyItem(step_no=step, warning=warning, ppe=ppe))
    return SafetyReport(items=items)


def _update(user: str) -> Instruction:
    # user mətnindən təlimat JSON-u və cavabları çıxar
    import json

    raw = user.split("Təlimat:\n", 1)[1].split("\n\nUstanın cavabları:", 1)[0]
    instr = Instruction.model_validate(json.loads(raw))
    answers = re.findall(r"- \(addım (\S+), sahə (\S+)\) Sual: (.*)\n  Ustanın cavabı: (.*)", user)
    # əvvəl addıma aid cavablar (köhnə nömrələrlə), sonra yeni addım əlavə edən ümumi cavablar
    answers.sort(key=lambda a: a[0] == "ümumi")
    for step_no, field, question, ans in answers:
        if step_no == "ümumi":
            if field == "new_step" and "klapan" in question.lower():
                if "lazım deyil" in ans.lower() or ans.strip().lower() in ("yox", "xeyr"):
                    instr.warnings.append("Təhlükəsizlik klapanının ayrıca yoxlanması bu avadanlıqda tələb olunmur (usta təsdiqi).")
                else:
                    instr.steps.insert(0, Step(no=0, action="Təhlükəsizlik klapanını yoxla", check=ans, critical=True))
            else:
                instr.warnings.append(ans)
            continue
        s = next((x for x in instr.steps if str(x.no) == step_no), None)
        if not s:
            continue
        if field == "action":
            s.action = ans
        elif field in ("parameter", "check", "if_wrong"):
            setattr(s, field, ans)
        elif not s.check:
            s.check = ans
    for i, s in enumerate(instr.steps, 1):
        s.no = i
    return instr


STOP = {"olmal", "neçə", "nədir", "necə", "hansı", "lazım", "edilm", "etmək", "etməl", "olsa", "olanda", "sonra",
        "əvvəl", "nəyi", "harada", "niyə", "zaman", "vaxt"}


def _words(t: str) -> set[str]:
    return {w[:5] for w in re.findall(r"\w+", t.lower()) if len(w) > 3} - STOP


def _qa(user: str) -> QAAnswer:
    import json

    raw = user.split("Təlimat:\n", 1)[1].split("\n\nOperatorun sualı:", 1)[0]
    q = user.rsplit("Operatorun sualı: ", 1)[1]
    instr = Instruction.model_validate(json.loads(raw))
    qw = _words(q)
    best, score = None, 0
    for s in instr.steps:
        sc = 2 * len(qw & _words(" ".join(filter(None, [s.action, s.parameter])))) + len(
            qw & _words(" ".join(filter(None, [s.check, s.if_wrong, s.safety]))))
        if sc > score:
            best, score = s, sc
    if not best or score < 1:
        return QAAnswer(answerable=False, answer="Bu barədə təlimatda məlumat yoxdur. Sualınız ustaya göndərildi.")
    parts = [f"{ordinal(best.no)} addım: {best.action}."]
    if best.parameter:
        parts.append(f"Dəyər: {best.parameter}.")
    if best.check:
        parts.append(f"Yoxlama: {best.check}.")
    if best.if_wrong:
        parts.append(f"Səhv olarsa: {best.if_wrong}.")
    if best.safety:
        parts.append(f"Diqqət: {best.safety}")
    return QAAnswer(answerable=True, answer=" ".join(parts), source_steps=[best.no])


def _quiz(user: str) -> Quiz:
    import json

    instr = Instruction.model_validate(json.loads(user.split("Təlimat:\n", 1)[1]))
    qs = [QuizQuestion(step_no=None, question="Kompressoru işə salmazdan əvvəl ilk nə edilməlidir?",
                       options=[instr.steps[0].action, "START düyməsini basmaq", "Çıxış kranını açmaq"],
                       correct_index=0, explanation=f"1-ci addım: {instr.steps[0].action}.")]
    for s in instr.steps:
        if s.critical and s.parameter and len(qs) < 4:
            qs.append(QuizQuestion(step_no=s.no, question=f"\"{s.action}\" addımında düzgün dəyər hansıdır?",
                                   options=["Dəyər vacib deyil", s.parameter, "Usta gələndə soruşmaq"],
                                   correct_index=1, explanation=f"{ordinal(s.no)} addım: {s.parameter}."))
    qs.append(QuizQuestion(step_no=None, question="Kompressordan qəribə səs gəlsə nə etməlisiniz?",
                           options=["İşləməyə davam etmək", "Dərhal söndürmək və ustaya xəbər vermək", "Təzyiqi artırmaq"],
                           correct_index=1, explanation="Qəribə səs nasazlıq əlamətidir, dərhal söndürün."))
    return Quiz(questions=qs[:4])


def _vision(user: str):
    """Offline rejimdə foto analiz olunmur: demo üçün düymə addımında ziddiyyət simulyasiya edilir."""
    from .schemas import VisionCheck

    step_line = user.split("\n")[1].lower()
    if "düymə" in step_line or "start" in step_line:
        return VisionCheck(status="mismatch",
                           observation="Fotoda yaşıl START düyməsi panelin ön tərəfində deyil, arxa tərəfində, ana açarın yanında görünür.",
                           question="Fotoda yaşıl START düyməsi panelin arxa tərəfindədir. Addımda düymənin yerini düzgün yazaq? Düzgün təsviri deyin.")
    return VisionCheck(status="match", observation="Fotodakı elementlər addımın təsviri ilə uyğun gəlir.", question=None)


def respond(agent: str, user: str, schema: Type[BaseModel]):
    time.sleep(0.9)  # canlı agent panelində addımlar görünsün deyə
    import json

    if agent == "structurer":
        return _parse(user.split("Ustanın izahı:\n", 1)[-1])
    if agent == "gap":
        return _gap(Instruction.model_validate(json.loads(user.split("Təlimat:\n", 1)[1])))
    if agent == "safety":
        return _safety(Instruction.model_validate(json.loads(user.split("Təlimat:\n", 1)[1])))
    if agent == "updater":
        return _update(user)
    if agent == "qa":
        return _qa(user)
    if agent == "quiz":
        return _quiz(user)
    if agent == "vision":
        return _vision(user)
    if agent == "conflict":
        a_raw, b_raw = user.split("Təlimat A:\n", 1)[1].split("\n\nTəlimat B:\n", 1)
        return _conflict(Instruction.model_validate(json.loads(a_raw)), Instruction.model_validate(json.loads(b_raw)))
    if agent == "sample":
        from .schemas import SampleAnswer, SampleBatch, SampleItem

        def one(q: str) -> str:
            q = q.lower()
            if "düymə" in q or "start" in q:
                return "Panelin arxa tərəfindəki yaşıl START düyməsini bas"
            return "Bəli, düzdür, bu addımı belə yerinə yetirin"

        if schema is SampleBatch:
            qs = re.findall(r"(?m)^(\d+)\. (.+)$", user.split("Ustaya suallar:", 1)[-1])
            return SampleBatch(answers=[SampleItem(no=int(n), answer=one(t)) for n, t in qs])
        return SampleAnswer(answer=one(user.rsplit("Ustaya", 1)[-1]))
    raise ValueError(agent)


def _nums(t: str | None) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)?", t or ""))


def _conflict(a: Instruction, b: Instruction):
    """Qaydalarla iki təlimatın fərqləri (AI olmadan)."""
    from .schemas import ConflictReport, Difference

    def sim(x: Step, y: Step) -> float:
        wa, wb = _words(x.action), _words(y.action)
        return len(wa & wb) / max(1, min(len(wa), len(wb)))

    def risky(s: Step) -> str:
        return "high" if s.critical or s.safety or re.search(r"klapan|pərdə|təhlükəsiz|kilid", s.action, re.I) else "medium"

    diffs: list = []
    pairs, used = [], set()
    for sa in a.steps:
        best = max(((sim(sa, sb), sb) for sb in b.steps if sb.no not in used), key=lambda x: x[0], default=(0, None))
        if best[0] >= 0.34:
            pairs.append((sa, best[1]))
            used.add(best[1].no)
        else:
            diffs.append(Difference(aspect="missing_step", topic=sa.action, a=sa.action, b="Yoxdur", a_step=sa.no,
                                    b_step=None, risk=risky(sa), why="Bu addım yalnız A təlimatında var."))
    for sb in b.steps:
        if sb.no not in used:
            diffs.append(Difference(aspect="missing_step", topic=sb.action, a="Yoxdur", b=sb.action, a_step=None,
                                    b_step=sb.no, risk=risky(sb), why="Bu addım yalnız B təlimatında var."))
    for sa, sb in pairs:
        va = "; ".join(filter(None, [sa.parameter, sa.check, sa.if_wrong]))
        vb = "; ".join(filter(None, [sb.parameter, sb.check, sb.if_wrong]))
        if _nums(va) != _nums(vb) and (_nums(va) or _nums(vb)):
            diffs.append(Difference(aspect="value", topic=sa.action, a=va or "Göstərilməyib", b=vb or "Göstərilməyib",
                                    a_step=sa.no, b_step=sb.no, risk="high" if sa.critical or sb.critical else "medium",
                                    why="Dəyərlər fərqlidir: səhv dəyər avadanlığı zədələyə bilər."))
        elif bool(sa.if_wrong) != bool(sb.if_wrong):
            diffs.append(Difference(aspect="check", topic=sa.action, a=sa.if_wrong or "Səhv olarsa nə etmək yazılmayıb",
                                    b=sb.if_wrong or "Səhv olarsa nə etmək yazılmayıb", a_step=sa.no, b_step=sb.no,
                                    risk="medium", why="Birində qəza halında nə etmək lazım olduğu yazılmayıb."))
    order_b = [sb.no for _, sb in pairs]
    if order_b != sorted(order_b):
        diffs.append(Difference(aspect="order", topic="Addımların ardıcıllığı", a=" → ".join(sa.action for sa, _ in pairs),
                                b=" → ".join(sb.action for _, sb in sorted(pairs, key=lambda p: p[1].no)),
                                risk="medium", why="Addımların sırası fərqlidir."))
    if set(a.ppe) != set(b.ppe):
        diffs.append(Difference(aspect="safety", topic="Fərdi mühafizə vasitələri", a=", ".join(a.ppe) or "Yoxdur",
                                b=", ".join(b.ppe) or "Yoxdur", risk="low", why="Fərdi mühafizə vasitələri fərqlidir."))
    rank = {"high": 0, "medium": 1, "low": 2}
    diffs.sort(key=lambda d: rank[d.risk])
    diffs = diffs[:8]
    a_only = sum(1 for d in diffs if d.risk == "high" and d.b == "Yoxdur")
    b_only = sum(1 for d in diffs if d.risk == "high" and d.a == "Yoxdur")
    rec = "merge" if a_only and b_only else ("b" if b_only or len(b.steps) >= len(a.steps) else "a")
    high = sum(1 for d in diffs if d.risk == "high")
    text = {"a": "A təlimatı daha tamdır, onu saxlamaq tövsiyə olunur.",
            "b": "B təlimatında əlavə təhlükəsizlik və yoxlama var, onu seçmək tövsiyə olunur.",
            "merge": "Hər təlimatda digərində olmayan vacib addım var: ikisini birləşdirmək tövsiyə olunur."}[rec]
    return ConflictReport(summary=f"Eyni avadanlıq üçün iki təlimat arasında {len(diffs)} fərq tapıldı, {high} yüksək riskli.",
                          differences=diffs, recommended=rec, recommendation=text)
