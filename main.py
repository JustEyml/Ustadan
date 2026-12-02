"""UstaBilik: ustanın biliyini QR kodlu iş təlimatına çevirən çoxagentli sistem."""
import asyncio
import hashlib
import io
import json
import os
import threading
import time
import uuid
from pathlib import Path

import httpx
import qrcode
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel

from . import agents, llm, scores, seed
from .schemas import Instruction

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
DATA = ROOT / "data"
DATA.mkdir(parents=True, exist_ok=True)
STORE_FILE = DATA / "store.json"
TTS_CACHE = DATA / "tts"
TTS_CACHE.mkdir(exist_ok=True)
PHOTOS = DATA / "photos"
PHOTOS.mkdir(exist_ok=True)
MEDIA = DATA / "media"
MEDIA.mkdir(exist_ok=True)
MEDIA_MAX_MB = int(os.getenv("MEDIA_MAX_MB", "200"))

app = FastAPI(title="UstaBilik")

# ---------------------------------------------------------------- yaddaş
_lock = threading.Lock()
STORE: dict[str, dict] = json.loads(STORE_FILE.read_text("utf-8")) if STORE_FILE.exists() else {}
EVENTS: dict[str, list[dict]] = {}


def seed_on() -> bool:
    return os.getenv("DEMO_SEED", "1") != "0"


def add_seed():
    """Nümunə təlimatları əlavə edir (artıq varsa toxunmur)."""
    for rid, r in seed.records().items():
        STORE.setdefault(rid, r)


# ---------------------------------------------------------------- avadanlıq (bilik bazası, ziddiyyət yoxlaması)
CATEGORIES = [("kompressor", "Kompressor"), ("nasos", "Nasos"), ("pres", "Pres"), ("cnc", "Dəzgah"), ("dəzgah", "Dəzgah"),
              ("tokar", "Dəzgah"), ("freze", "Dəzgah"), ("qaynaq", "Qaynaq"), ("konveyer", "Konveyer"), ("lent", "Konveyer"),
              ("generator", "Generator"), ("qazan", "Qazan"), ("soyuducu", "Soyuducu"), ("kran", "Qaldırıcı"),
              ("mühərrik", "Mühərrik")]
CATEGORY_NAMES = sorted({c for _, c in CATEGORIES} | {"Digər"})


def equipment(rec: dict) -> dict:
    eq = dict(rec.get("equipment") or {})
    ins = rec.get("instruction") or {}
    if not eq.get("name"):
        eq["name"] = ins.get("equipment") or "Avadanlıq"
    if not eq.get("category") or eq["category"] == "auto":
        text = f"{eq['name']} {ins.get('title', '')} {rec.get('master_text', '')[:200]}".lower()
        eq["category"] = next((c for k, c in CATEGORIES if k in text), "Digər")
    eq.setdefault("workshop", "")
    eq.setdefault("code", "")
    eq["workshop"] = eq["workshop"] or "Sex göstərilməyib"
    return eq


def equipment_key(rec: dict) -> str:
    eq = equipment(rec)
    if eq.get("code"):
        return "kod:" + eq["code"].lower().replace(" ", "").replace("-", "")
    return f"ad:{eq['name'].lower()}|{eq['workshop'].lower()}"


def save():
    with _lock:
        STORE_FILE.write_text(json.dumps(STORE, ensure_ascii=False, indent=1), "utf-8")


if seed_on():
    add_seed()


def emit(rid: str, agent: str, state: str, text: str = ""):
    EVENTS.setdefault(rid, []).append({"agent": agent, "state": state, "text": text, "t": time.time()})


def get(rid: str) -> dict:
    if rid not in STORE:
        raise HTTPException(404, "Təlimat tapılmadı")
    return STORE[rid]


def instr_of(rec: dict) -> Instruction:
    return Instruction.model_validate(rec["instruction"])


def apply_safety(instr: Instruction, report) -> Instruction:
    for item in report.items:
        step = next((s for s in instr.steps if s.no == item.step_no), None)
        if step and not step.safety:
            step.safety = item.warning
        elif not step and item.warning not in instr.warnings:
            instr.warnings.append(item.warning)
        for p in item.ppe:
            if p not in instr.ppe:
                instr.ppe.append(p)
    return instr


MAX_GAP_ROUNDS = int(os.getenv("MAX_GAP_ROUNDS", "2"))  # ilkin + 1 təkrar tur; demo sonsuz dövrə girməsin


def set_gaps(rec: dict, report):
    # cavablanmış suallar qalır, köhnə cavabsız boşluq sualları yeniləri ilə əvəz olunur
    kept = [q for q in rec["questions"] if q.get("answer") or q["source"] != "gap"]
    rnd = len(rec["history"]) + 1
    for g in report.questions:
        kept.append({"id": uuid.uuid4().hex[:8], "round": rnd, "step_no": g.step_no, "kind": g.kind, "field": g.field,
                     "question": g.question, "answer": None, "source": "gap"})
    rec["questions"] = kept
    rec["completeness"] = report.completeness
    rec["history"].append({"version": rec["version"], "completeness": report.completeness})


# ---------------------------------------------------------------- agent axınları
def run_initial(rid: str):
    rec = STORE[rid]
    try:
        emit(rid, "structurer", "running", "Ustanın izahı addımlara bölünür")
        instr = agents.structurer(rec["master_text"])
        emit(rid, "structurer", "done", f"{len(instr.steps)} addım, {sum(s.critical for s in instr.steps)} kritik")

        emit(rid, "gap", "running", "Çatışmayan məlumat axtarılır")
        emit(rid, "safety", "running", "Risklər yoxlanılır")
        results: dict = {}

        def _g():
            results["gap"] = agents.gap_finder(instr)

        def _s():
            results["safety"] = agents.safety(instr)

        threads = [threading.Thread(target=_g), threading.Thread(target=_s)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        if "gap" not in results or "safety" not in results:
            raise llm.LLMError("Yoxlama agentlərindən biri cavab vermədi")
        gap, saf = results["gap"], results["safety"]
        emit(rid, "safety", "done", f"{len(saf.items)} xəbərdarlıq")
        emit(rid, "gap", "done", f"{len(gap.questions)} sual, tamlıq {gap.completeness}%")

        instr = apply_safety(instr, saf)
        rec["instruction"] = instr.model_dump()
        set_gaps(rec, gap)
        rec["status"] = "draft"
        save()
        emit(rid, "system", "done", "Qaralama hazırdır, ustanın cavabları gözlənilir")
    except Exception as e:  # noqa: BLE001
        rec["status"] = "error"
        save()
        emit(rid, "system", "error", str(e))


def _words(t: str) -> set[str]:
    import re

    return {w[:5] for w in re.findall(r"\w+", (t or "").lower()) if len(w) > 2}


def remap_steps(rec: dict, old: Instruction, new: Instruction):
    """Yeniləmədən sonra addım nömrələri dəyişə bilər: foto və bildirişləri yeni nömrələrə köçür."""
    mapping = {}
    for o in old.steps:
        best = max(new.steps, key=lambda n: (len(_words(o.action) & _words(n.action)), -abs(n.no - o.no)), default=None)
        if best:
            mapping[o.no] = best.no
    for item in rec["questions"]:
        if item.get("step_no") in mapping and not item.get("answer"):
            item["step_no"] = mapping[item["step_no"]]
    for item in rec.get("photos", []) + rec.get("flags", []) + rec.get("media", []):
        if item.get("step_no") in mapping:
            item["step_no"] = mapping[item["step_no"]]


def run_update(rid: str):
    rec = STORE[rid]
    try:
        pairs = [q for q in rec["questions"] if q.get("answer") and not q.get("applied")]
        emit(rid, "updater", "running", f"{len(pairs)} cavab təlimata əlavə olunur")
        old = instr_of(rec)
        instr = agents.updater(old, pairs)
        remap_steps(rec, old, instr)
        for q in pairs:
            q["applied"] = True
        rec["version"] += 1
        emit(rid, "updater", "done", f"Versiya v{rec['version']}")

        emit(rid, "gap", "running", "Yenidən yoxlanılır")
        rounds = len(rec["history"])  # neçə yoxlama turu olub
        asked = [q for q in rec["questions"] if q["source"] == "gap"]
        if rounds >= MAX_GAP_ROUNDS:
            gap = agents.gap_finder(instr, asked, max_questions=0)
            gap.questions = []
            note = "son yoxlama turu, yeni sual verilmir"
        else:
            gap = agents.gap_finder(instr, asked, max_questions=3)
            if gap.completeness >= 90:
                gap.questions = []
            note = f"{len(gap.questions)} yeni sual" if gap.questions else "yeni sual yoxdur, təsdiqləyə bilərsiniz"
        emit(rid, "gap", "done", f"Tamlıq {gap.completeness}%, {note}")
        rec["instruction"] = instr.model_dump()
        set_gaps(rec, gap)
        if rec["status"] == "approved":  # təsdiqlənmiş təlimat dəyişdi: testi yenilə, operatorlar yenidən keçəcək
            emit(rid, "quiz", "running", "Yeni versiya üçün test yenilənir")
            rec["quiz"] = [x.model_dump() for x in agents.quiz(instr).questions]
            emit(rid, "quiz", "done", f"v{rec['version']} üçün {len(rec['quiz'])} test sualı")
        save()
        emit(rid, "system", "done", f"v{rec['version']} hazırdır")
    except Exception as e:  # noqa: BLE001
        emit(rid, "system", "error", str(e))


def run_approve(rid: str):
    rec = STORE[rid]
    try:
        emit(rid, "quiz", "running", "Attestasiya testi hazırlanır")
        q = agents.quiz(instr_of(rec))
        rec["quiz"] = [x.model_dump() for x in q.questions]
        emit(rid, "quiz", "done", f"{len(q.questions)} test sualı")
        others = [r for r in STORE.values() if r["id"] != rid and r.get("status") == "approved"
                  and r.get("instruction") and equipment_key(r) == equipment_key(rec)]
        if others and not (rec.get("conflict") or {}).get("status") == "resolved":
            other = max(others, key=lambda r: r.get("approved_at") or 0)
            eq = equipment(rec)
            emit(rid, "conflict", "running", f"{eq['code'] or eq['name']} üçün {other.get('author', 'usta')} ustanın təlimatı ilə tutuşdurulur")
            report = agents.conflict(instr_of(other), instr_of(rec))
            high = sum(1 for d in report.differences if d.risk == "high")
            rec["conflict"] = {"with": other["id"], "status": "pending", "created": time.time(), "report": report.model_dump()}
            rec["status"] = "review"
            save()
            emit(rid, "conflict", "done", f"{len(report.differences)} fərq ({high} yüksək riskli), hesabat supervayzerə göndərildi")
            emit(rid, "system", "done", "Eyni avadanlıq üçün başqa təlimat var: supervayzerin qərarı gözlənilir")
            return
        rec["status"] = "approved"
        rec.setdefault("approved_at", time.time())
        save()
        emit(rid, "system", "done", "Təsdiqləndi, QR kod hazırdır")
    except Exception as e:  # noqa: BLE001
        emit(rid, "system", "error", str(e))


def start(fn, rid: str):
    threading.Thread(target=fn, args=(rid,), daemon=True).start()


# ---------------------------------------------------------------- səhifələr
@app.get("/")
def master_page():
    return FileResponse(STATIC / "master.html")


@app.get("/op/{rid}")
def operator_page(rid: str):
    get(rid)
    return FileResponse(STATIC / "operator.html")


@app.get("/static/{name}")
def static_file(name: str):
    path = (STATIC / name).resolve()
    if path.parent != STATIC or not path.exists():
        raise HTTPException(404)
    # brauzer köhnə CSS/JS-i yadda saxlamasın: yeni versiyanı kopyalayanda dəyişiklik dərhal görünsün
    return FileResponse(path, headers={"Cache-Control": "no-cache"})


# ---------------------------------------------------------------- API
class NewInstruction(BaseModel):
    text: str
    author: str = "Usta"
    code: str = ""
    category: str = "auto"
    workshop: str = ""


class Decision(BaseModel):
    choices: list[str]
    supervisor: str = "Supervayzer"
    note: str = ""


class Answers(BaseModel):
    answers: dict[str, str]
    master: str = "Usta"


class Viewer(BaseModel):
    operator: str = "Operator"


class Ask(BaseModel):
    question: str
    operator: str = "Operator"


class QuizSubmit(BaseModel):
    operator: str = "Operator"
    answers: list[int]


class LogStep(BaseModel):
    operator: str = "Operator"
    step_no: int


@app.get("/api/config")
def config():
    from .mock import DEMO_TEXT

    return {**llm.status(), "demo_text": DEMO_TEXT, "tts": tts_engine()}


@app.get("/api/llm-check")
def llm_check():
    """AI-yə kiçik test sorğusu göndərir və nəticəni və ya dəqiq xətanı qaytarır."""
    from .schemas import QAAnswer

    st = llm.status()
    if st["mode"] == "mock":
        return {**st, "ok": False, "error": "AI qoşulmayıb: GEMINI_API_KEY tapılmadı" if not st["forced_mode"]
                else "LLM_MODE=mock yazılıb, AI məcburi söndürülüb"}
    try:
        t = time.time()
        llm.call_structured("check", "Qısa cavab ver.", "Test: 'salam' sözünü cavab kimi yaz, answerable=true.", QAAnswer)
        return {**st, "ok": True, "seconds": round(time.time() - t, 1)}
    except Exception as e:  # noqa: BLE001
        return {**st, "ok": False, "error": str(e)}


@app.get("/api/instructions")
def list_instructions():
    return [{"id": r["id"], "title": (r.get("instruction") or {}).get("title", "..."), "version": r["version"],
             "status": r["status"], "completeness": r.get("completeness")} for r in STORE.values()]


@app.post("/api/instructions")
def create_instruction(body: NewInstruction):
    if not body.text.strip():
        raise HTTPException(400, "İzah boşdur")
    rid = uuid.uuid4().hex[:8]
    STORE[rid] = {"id": rid, "master_text": body.text, "version": 1, "status": "processing", "instruction": None,
                  "completeness": None, "questions": [], "history": [], "quiz": None, "logs": [], "photos": [], "flags": [],
                  "created": time.time(), "author": body.author.strip() or "Usta",
                  "equipment": {"code": body.code.strip().upper(), "category": body.category or "auto",
                                "workshop": body.workshop.strip()}}
    save()
    start(run_initial, rid)
    return {"id": rid}


@app.get("/api/instructions/{rid}")
def read_instruction(rid: str):
    rec = dict(get(rid))
    rec.pop("quiz", None)
    rec["equipment"] = equipment(rec)
    if rec.get("replaced_by") in STORE:
        rec["replaced_title"] = (STORE[rec["replaced_by"]].get("instruction") or {}).get("title")
    return rec


@app.post("/api/instructions/{rid}/answers")
def submit_answers(rid: str, body: Answers):
    rec = get(rid)
    n = 0
    for q in rec["questions"]:
        a = body.answers.get(q["id"], "").strip()
        if a:
            q["answer"], q["applied"] = a, False
            q["answered_by"], q["answered_at"] = body.master.strip() or "Usta", time.time()
            n += 1
    if not n:
        raise HTTPException(400, "Heç bir cavab yoxdur")
    save()
    start(run_update, rid)
    return {"ok": True}


@app.post("/api/instructions/{rid}/samples")
def sample_answers(rid: str):
    rec = get(rid)
    open_qs = [q for q in rec["questions"] if not q.get("answer")]
    if not open_qs:
        return {"answers": {}}
    try:
        return {"answers": agents.sample_answers(instr_of(rec), open_qs)}
    except llm.LLMError as e:
        raise HTTPException(502, str(e))


@app.post("/api/instructions/{rid}/questions/{qid}/sample")
def sample_answer(rid: str, qid: str):
    rec = get(rid)
    q = next((q for q in rec["questions"] if q["id"] == qid), None)
    if not q:
        raise HTTPException(404, "Sual tapılmadı")
    try:
        return {"answer": agents.sample_answer(instr_of(rec), q)}
    except llm.LLMError as e:
        raise HTTPException(502, str(e))


@app.post("/api/instructions/{rid}/approve")
def approve(rid: str):
    get(rid)
    start(run_approve, rid)
    return {"ok": True}


@app.get("/api/instructions/{rid}/events")
async def events(rid: str, request: Request, since: int = 0):
    get(rid)

    async def stream():
        i = since
        idle = 0
        while not await request.is_disconnected():
            evs = EVENTS.get(rid, [])
            while i < len(evs):
                yield f"data: {json.dumps(evs[i], ensure_ascii=False)}\n\n"
                i += 1
                idle = 0
            idle += 1
            if idle % 50 == 0:
                yield ": ping\n\n"
            await asyncio.sleep(0.2)

    return StreamingResponse(stream(), media_type="text/event-stream")


def public_base(request: Request) -> str:
    # Render kimi hostinqlərdə xarici https ünvanı RENDER_EXTERNAL_URL-dədir
    base = os.getenv("PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL") or str(request.base_url)
    return base.rstrip("/")


@app.get("/api/instructions/{rid}/qr.png")
def qr_png(rid: str, request: Request):
    get(rid)
    img = qrcode.make(f"{public_base(request)}/op/{rid}", box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return Response(buf.getvalue(), media_type="image/png")


@app.post("/api/instructions/{rid}/ask")
def ask(rid: str, body: Ask):
    rec = get(rid)
    short = body.question if len(body.question) <= 70 else body.question[:67] + "..."
    emit(rid, "qa", "running", f"{body.operator} soruşur: «{short}»")
    try:
        res = agents.answer(instr_of(rec), body.question)
    except Exception as e:
        emit(rid, "qa", "error", f"Q&A xətası: {e}")
        raise HTTPException(502, str(e))
    if res.answerable:
        src = ", ".join(ordinal(n) for n in res.source_steps)
        emit(rid, "qa", "done", f"Təlimatdan cavablandı{f' ({src} addım)' if src else ''}: «{short}»")
    else:
        rec["questions"].append({"id": uuid.uuid4().hex[:8], "step_no": None, "kind": "operator",
                                 "question": body.question, "answer": None, "source": "operator",
                                 "asked_by": body.operator})
        emit(rid, "qa", "done", f"Təlimatda cavab yoxdur, sual ustaya göndərildi: «{short}»")
    rec["logs"].append({"t": time.time(), "operator": body.operator, "type": "ask", "q": body.question,
                        "answerable": res.answerable})
    save()
    if not res.answerable:
        emit(rid, "system", "done", "Operatorun yeni sualı ustanın siyahısına əlavə olundu")
    return res.model_dump()


# ---------------------------------------------------------------- təcili kömək (operator -> usta, dərhal)
class Urgent(BaseModel):
    question: str
    operator: str = "Operator"
    step_no: int | None = None


class UrgentAnswer(BaseModel):
    answer: str
    master: str = "Usta"


def contacts(rec: dict) -> dict:
    """Zəng nömrələri .env-dən: MASTER_PHONE, SUPERVISOR_PHONE (yazılmayıbsa demo nömrə göstərilir)."""
    mp, sp = os.getenv("MASTER_PHONE", "").strip(), os.getenv("SUPERVISOR_PHONE", "").strip()
    return {"master": {"name": rec.get("author") or "Usta", "phone": mp or "+994500000001", "demo": not mp},
            "supervisor": {"name": os.getenv("SUPERVISOR_NAME", "Növbə supervayzeri"), "phone": sp or "+994500000002",
                           "demo": not sp}}


@app.get("/api/instructions/{rid}/contacts")
def get_contacts(rid: str):
    return contacts(get(rid))


@app.post("/api/instructions/{rid}/urgent")
def send_urgent(rid: str, body: Urgent):
    rec = get(rid)
    text = body.question.strip()
    if not text:
        raise HTTPException(400, "Sual boşdur")
    q = {"id": uuid.uuid4().hex[:8], "step_no": body.step_no, "kind": "urgent", "field": "other", "question": text,
         "answer": None, "source": "operator", "asked_by": body.operator, "urgent": True, "t": time.time()}
    rec["questions"].append(q)
    rec["logs"].append({"t": time.time(), "operator": body.operator, "type": "urgent", "q": text})
    save()
    emit(rid, "urgent", "running", f"🆘 {body.operator}: «{text[:70]}» (cavab gözləyir)")
    emit(rid, "system", "done", "Təcili sual gəldi")
    return {"id": q["id"]}


@app.get("/api/instructions/{rid}/urgent/{qid}")
def urgent_status(rid: str, qid: str):
    q = next((x for x in get(rid)["questions"] if x["id"] == qid), None)
    if not q:
        raise HTTPException(404)
    return {"answer": q.get("answer"), "answered_by": q.get("answered_by"), "answered_at": q.get("answered_at")}


@app.post("/api/instructions/{rid}/urgent/{qid}/answer")
def urgent_answer(rid: str, qid: str, body: UrgentAnswer):
    rec = get(rid)
    q = next((x for x in rec["questions"] if x["id"] == qid), None)
    if not q:
        raise HTTPException(404)
    if not body.answer.strip():
        raise HTTPException(400, "Cavab boşdur")
    # applied=False: növbəti "Cavabları göndər" zamanı bu bilik təlimata da yazılacaq
    q.update(answer=body.answer.strip(), applied=False, answered_by=body.master.strip() or "Usta", answered_at=time.time())
    save()
    mins = max(1, round((q["answered_at"] - q.get("t", q["answered_at"])) / 60))
    emit(rid, "urgent", "done", f"Usta {mins} dəqiqəyə cavab verdi: «{q['answer'][:60]}»")
    emit(rid, "system", "done", "Təcili suala cavab verildi")
    return {"ok": True}


@app.get("/api/urgent")
def open_urgent():
    """Usta panelinin yuxarısında göstərmək üçün bütün təlimatlardakı cavabsız təcili suallar."""
    out = []
    for r in STORE.values():
        for q in r.get("questions", []):
            if q.get("urgent") and not q.get("answer"):
                out.append({"rid": r["id"], "qid": q["id"], "question": q["question"], "operator": q.get("asked_by"),
                            "step_no": q.get("step_no"), "t": q.get("t"),
                            "title": (r.get("instruction") or {}).get("title", "")})
    return sorted(out, key=lambda x: x["t"] or 0)


@app.get("/api/instructions/{rid}/quiz")
def get_quiz(rid: str):
    rec = get(rid)
    if rec.get("status") != "approved":
        raise HTTPException(409, "Təlimat hələ təsdiqlənməyib")
    if not rec.get("quiz"):  # nümunə təlimatlar üçün test ilk dəfə lazım olanda yaradılır
        rec["quiz"] = [x.model_dump() for x in agents.quiz(instr_of(rec)).questions]
        save()
    return [{"question": q["question"], "options": q["options"], "step_no": q["step_no"]} for q in rec["quiz"]]


@app.post("/api/instructions/{rid}/quiz")
def submit_quiz(rid: str, body: QuizSubmit):
    rec = get(rid)
    quiz = rec.get("quiz") or []
    wrong = [{"question": q["question"], "explanation": q["explanation"], "step_no": q["step_no"]}
             for i, q in enumerate(quiz) if i >= len(body.answers) or body.answers[i] != q["correct_index"]]
    score = round(100 * (len(quiz) - len(wrong)) / max(len(quiz), 1))
    passed = not wrong  # bütün suallar düzgün olmalıdır: kritik addımlarda səhvə yer yoxdur
    rec["logs"].append({"t": time.time(), "operator": body.operator, "type": "quiz", "score": score, "passed": passed,
                        "version": rec.get("version")})
    save()
    emit(rid, "quiz", "done", f"{body.operator}: attestasiya {'keçdi ✔' if passed else 'keçmədi ✖'} ({score}%)")
    return {"score": score, "passed": passed, "wrong": wrong}


@app.post("/api/instructions/{rid}/log")
def log_step(rid: str, body: LogStep):
    rec = get(rid)
    rec["logs"].append({"t": time.time(), "operator": body.operator, "type": "step", "step_no": body.step_no})
    save()
    return {"ok": True}


@app.post("/api/instructions/{rid}/view")
def log_view(rid: str, body: Viewer):
    rec = get(rid)
    rec["logs"].append({"t": time.time(), "operator": body.operator, "type": "view"})
    save()
    return {"ok": True}


# ---------------------------------------------------------------- demo üçün sıfırlama
@app.post("/api/reset")
def reset_all():
    """Bütün təlimatları, sualları, fotoları və istifadəçi fəaliyyətini silir (ilkin vəziyyət).
    Səs faylları (data/tts) saxlanılır ki, növbəti demoda səs dərhal oxunsun."""
    import shutil

    with _lock:
        STORE.clear()
    EVENTS.clear()
    save()
    for folder in (PHOTOS, MEDIA):
        if folder.exists():
            shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(exist_ok=True)
    if seed_on():
        add_seed()
        save()
    return {"ok": True}


# ---------------------------------------------------------------- bilik bazası
def summary(rec: dict) -> dict:
    ins = rec.get("instruction") or {}
    logs = rec.get("logs", [])
    return {"id": rec["id"], "title": ins.get("title") or "Hazırlanır...", "version": rec.get("version"),
            "status": rec.get("status"), "author": rec.get("author") or "Usta", "completeness": rec.get("completeness"),
            "equipment": equipment(rec), "key": equipment_key(rec), "steps": len(ins.get("steps") or []),
            "critical": sum(1 for x in ins.get("steps") or [] if x.get("critical")),
            "trained": len({lg["operator"] for lg in logs if lg.get("type") == "quiz" and lg.get("passed")}),
            "questions": sum(1 for lg in logs if lg.get("type") == "ask"),
            "created": rec.get("created"), "approved_at": rec.get("approved_at"),
            "conflict": (rec.get("conflict") or {}).get("status"), "replaced_by": rec.get("replaced_by"),
            "purpose": ins.get("purpose") or "", "seed": rec.get("seed", False),
            "text": " ".join([ins.get("title", ""), ins.get("purpose", "")] + [x.get("action", "") for x in ins.get("steps") or []])}


@app.get("/kb")
def kb_page():
    return FileResponse(STATIC / "kb.html")


@app.get("/api/kb")
def kb():
    items = [summary(r) for r in STORE.values() if r.get("instruction")]
    return {"items": items, "categories": CATEGORY_NAMES}


# ---------------------------------------------------------------- supervayzer: ziddiyyətli təlimatlar
@app.get("/supervisor")
def supervisor_page():
    return FileResponse(STATIC / "supervisor.html")


@app.get("/api/conflicts")
def conflicts():
    out = []
    for r in STORE.values():
        c = r.get("conflict")
        if not c or c.get("with") not in STORE:
            continue
        a = STORE[c["with"]]
        out.append({"id": r["id"], "status": c["status"], "created": c.get("created"), "report": c["report"],
                    "decision": c.get("decision"), "equipment": equipment(r),
                    "a": {**summary(a), "instruction": a["instruction"]}, "b": {**summary(r), "instruction": r["instruction"]}})
    out.sort(key=lambda x: (x["status"] != "pending", -(x["created"] or 0)))
    return out


def merge_instructions(a: Instruction, b: Instruction, diffs: list[dict], choices: list[str]) -> Instruction:
    """B əsasında birləşdirir: supervayzer hansı fərqdə A-nı seçibsə, o hissə A-dan götürülür."""
    from .schemas import Step

    steps = {s.no: s for s in b.steps}
    a_steps = {s.no: s for s in a.steps}
    inserts, removes = [], set()
    ppe = list(b.ppe)
    for d, ch in zip(diffs, choices):
        if ch != "a":
            continue
        an, bn = d.get("a_step"), d.get("b_step")
        if d["aspect"] == "safety" and not an and not bn:
            ppe = list(a.ppe)
        elif an in a_steps and bn in steps:
            src = a_steps[an]
            steps[bn] = Step(**{**src.model_dump(), "no": bn})
        elif an in a_steps and not bn:
            inserts.append(a_steps[an])
        elif bn in steps and not an:
            removes.add(bn)
    new = [s for n, s in sorted(steps.items()) if n not in removes]
    for s in inserts:  # A-dakı yeri ilə təxmini eyni yerə qoy
        new.insert(min(max(s.no - 1, 0), len(new)), Step(**s.model_dump()))
    for i, s in enumerate(new, 1):
        s.no = i
    return Instruction(**{**b.model_dump(), "steps": [s.model_dump() for s in new], "ppe": ppe})


def run_decision(rid: str, body: Decision):
    rec = STORE[rid]
    c = rec["conflict"]
    a = STORE[c["with"]]
    diffs = c["report"]["differences"]
    choices = (body.choices + ["b"] * len(diffs))[:len(diffs)]
    now = time.time()
    try:
        if all(ch == "a" for ch in choices):
            rec["status"] = "rejected"
            rec["replaced_by"] = a["id"]
            result = f"A ({a.get('author')}) saxlanıldı, B rədd edildi"
        else:
            if any(ch == "a" for ch in choices):
                emit(rid, "conflict", "running", "Supervayzerin seçimləri ilə təlimatlar birləşdirilir")
                merged = merge_instructions(instr_of(a), instr_of(rec), diffs, choices)
                rec["instruction"] = merged.model_dump()
                rec["version"] += 1
                rec["history"].append({"version": rec["version"], "completeness": rec.get("completeness") or 0})
                result = "Təlimatlar birləşdirildi"
            else:
                result = f"B ({rec.get('author')}) təsdiqləndi"
            emit(rid, "quiz", "running", "Seçilmiş versiya üçün test hazırlanır")
            rec["quiz"] = [x.model_dump() for x in agents.quiz(instr_of(rec)).questions]
            emit(rid, "quiz", "done", f"{len(rec['quiz'])} test sualı")
            rec["status"] = "approved"
            rec["approved_at"] = now
            a["status"] = "archived"
            a["replaced_by"] = rid
        c["status"] = "resolved"
        c["decision"] = {"choices": choices, "supervisor": body.supervisor, "note": body.note, "t": now, "result": result}
        save()
        emit(rid, "conflict", "done", f"Supervayzer qərarı: {result}")
        emit(rid, "system", "done", result)
    except Exception as e:  # noqa: BLE001
        emit(rid, "system", "error", str(e))


@app.post("/api/conflicts/{rid}/decide")
def decide(rid: str, body: Decision):
    rec = get(rid)
    c = rec.get("conflict")
    if not c or c["status"] != "pending" or c.get("with") not in STORE:
        raise HTTPException(409, "Gözləyən ziddiyyət yoxdur")
    run_decision(rid, body)
    return {"ok": True, "result": c.get("decision", {}).get("result")}


# ---------------------------------------------------------------- xallar, profillər, reytinq
@app.get("/team")
def team_page():
    return FileResponse(STATIC / "team.html")


@app.get("/api/leaderboard")
def leaderboard():
    return scores.compute(STORE)


# ---------------------------------------------------------------- fotolar və uyğunsuzluq bildirişləri
def save_photo(rid: str, data: bytes) -> str:
    """Fotonu 1600 px-ə qədər kiçildib JPEG kimi saxlayır."""
    from PIL import Image, ImageOps

    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, "Şəkil oxunmadı") from e
    img.thumbnail((1600, 1600))
    pid = uuid.uuid4().hex[:10]
    folder = PHOTOS / rid
    folder.mkdir(exist_ok=True)
    img.save(folder / f"{pid}.jpg", "JPEG", quality=85)
    return pid


def run_vision(rid: str, step_no: int, pid: str):
    rec = STORE[rid]
    try:
        emit(rid, "vision", "running", f"{ordinal(step_no)} addım fotoda yoxlanılır")
        image = (PHOTOS / rid / f"{pid}.jpg").read_bytes()
        res = agents.vision_check(instr_of(rec), step_no, image)
        photo = next(p for p in rec["photos"] if p["id"] == pid)
        photo["check"] = res.model_dump()
        if res.status == "match":
            emit(rid, "vision", "done", f"{ordinal(step_no)} addım: foto ilə uyğundur")
        else:
            rec["questions"].append({"id": uuid.uuid4().hex[:8], "step_no": step_no, "kind": "photo_mismatch",
                                     "field": "action", "question": res.question or res.observation,
                                     "observation": res.observation, "photo": pid, "answer": None,
                                     "source": "vision"})
            word = "ziddiyyət" if res.status == "mismatch" else "aydın deyil"
            emit(rid, "vision", "done", f"{ordinal(step_no)} addım: {word}, ustaya sual verildi")
        save()
        emit(rid, "system", "done", "Foto yoxlaması bitdi")
    except Exception as e:  # noqa: BLE001
        emit(rid, "vision", "error", str(e))
        emit(rid, "system", "error", str(e))


def ordinal(n: int) -> str:
    from .mock import ordinal as _o

    return _o(n)


@app.post("/api/instructions/{rid}/photos")
async def upload_photo(rid: str, step_no: int = Form(...), file: UploadFile = File(...)):
    rec = get(rid)
    data = await file.read()
    if len(data) > 15_000_000:
        raise HTTPException(413, "Şəkil çox böyükdür")
    pid = save_photo(rid, data)
    rec.setdefault("photos", []).append({"id": pid, "step_no": step_no, "source": "master", "t": time.time()})
    save()
    threading.Thread(target=run_vision, args=(rid, step_no, pid), daemon=True).start()
    return {"id": pid}


@app.get("/api/photos/{rid}/{pid}.jpg")
def get_photo(rid: str, pid: str):
    path = (PHOTOS / rid / f"{pid}.jpg").resolve()
    if PHOTOS.resolve() not in path.parents or not path.exists():
        raise HTTPException(404)
    return FileResponse(path, media_type="image/jpeg")


# ---------------------------------------------------------------- addım mediası (istəyə bağlı: hər addıma bir şəkil və ya video)
VIDEO_TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".heic", ".heif"}


def _media_path(rid: str, m: dict) -> Path:
    return MEDIA / rid / f"{m['id']}{m['ext']}"


def _drop_media(rid: str, rec: dict, step_no: int) -> bool:
    items = rec.setdefault("media", [])
    old = [m for m in items if m.get("step_no") == step_no]
    for m in old:
        _media_path(rid, m).unlink(missing_ok=True)
    rec["media"] = [m for m in items if m.get("step_no") != step_no]
    return bool(old)


def _video_kind(head: bytes) -> str | None:
    if head[4:8] == b"ftyp":
        return ".mov" if head[8:10] == b"qt" else ".mp4"
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return ".webm"
    return None


@app.post("/api/instructions/{rid}/media")
async def upload_media(rid: str, step_no: int = Form(...), file: UploadFile = File(...)):
    """Ustanın addım üçün şəkli və ya videosu. Eyni addıma yeni fayl köhnəni əvəz edir."""
    rec = get(rid)
    steps = (rec.get("instruction") or {}).get("steps") or []
    if not any(x.get("no") == step_no for x in steps):
        raise HTTPException(404, "Addım tapılmadı")
    name = file.filename or "fayl"
    ext = Path(name).suffix.lower()
    ctype = file.content_type or ""
    mid = uuid.uuid4().hex[:10]
    folder = MEDIA / rid
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f"{mid}.part"
    size, head = 0, b""
    try:
        with tmp.open("wb") as f:
            while chunk := await file.read(1024 * 1024):
                if not head:
                    head = chunk[:16]
                size += len(chunk)
                if size > MEDIA_MAX_MB * 1024 * 1024:
                    raise HTTPException(413, f"Fayl çox böyükdür (ən çoxu {MEDIA_MAX_MB} MB)")
                f.write(chunk)
        if size == 0:
            raise HTTPException(400, "Fayl boşdur")
        vkind = _video_kind(head)
        if vkind and (ctype.startswith("video/") or ext in VIDEO_TYPES):
            item = {"kind": "video", "ext": vkind, "mime": VIDEO_TYPES[vkind]}
            tmp.replace(folder / f"{mid}{vkind}")
        elif ctype.startswith("image/") or ext in IMAGE_EXT:
            # şəkli telefonda tez açılsın deyə 1600 px JPEG-ə çeviririk (HEIC üçün pillow-heif lazımdır)
            from PIL import Image, ImageOps

            try:
                try:
                    import pillow_heif  # noqa: F401

                    pillow_heif.register_heif_opener()
                except ImportError:
                    pass
                img = ImageOps.exif_transpose(Image.open(tmp)).convert("RGB")
            except Exception as e:  # noqa: BLE001
                hint = " HEIC üçün: pip install pillow-heif, və ya şəkli JPG kimi göndərin." if ext in (".heic", ".heif") else ""
                raise HTTPException(415, "Şəkil oxunmadı." + hint) from e
            img.thumbnail((1600, 1600))
            img.save(folder / f"{mid}.jpg", "JPEG", quality=85)
            tmp.unlink(missing_ok=True)
            item = {"kind": "image", "ext": ".jpg", "mime": "image/jpeg"}
        else:
            raise HTTPException(415, "Bu format dəstəklənmir. Şəkil (JPG, PNG, WEBP, HEIC) və ya video (MP4, MOV, WEBM) seçin.")
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    _drop_media(rid, rec, step_no)
    rec["media"].append({"id": mid, "step_no": step_no, "name": name, "size": size, "t": time.time(), **item})
    save()
    word = "video" if item["kind"] == "video" else "şəkil"
    emit(rid, "system", "done", f"{ordinal(step_no)} addıma {word} əlavə olundu")
    return {"id": mid, "step_no": step_no, "kind": item["kind"], "size": size}


@app.delete("/api/instructions/{rid}/media/{step_no}")
def delete_media(rid: str, step_no: int):
    rec = get(rid)
    if not _drop_media(rid, rec, step_no):
        raise HTTPException(404, "Bu addımda şəkil və ya video yoxdur")
    save()
    emit(rid, "system", "done", f"{ordinal(step_no)} addımın şəkli/videosu silindi")
    return {"ok": True}


@app.get("/api/media/{rid}/{mid}")
def get_media(rid: str, mid: str):
    rec = get(rid)
    m = next((x for x in rec.get("media", []) if x["id"] == mid), None)
    path = _media_path(rid, m).resolve() if m else None
    if not path or MEDIA.resolve() not in path.parents or not path.exists():
        raise HTTPException(404)
    return FileResponse(path, media_type=m["mime"])  # Range dəstəyi: telefonda videonu irəli çəkmək olur


@app.post("/api/instructions/{rid}/flag")
async def flag_step(rid: str, step_no: int = Form(...), note: str = Form(""), operator: str = Form("Operator"),
                    file: UploadFile | None = File(None)):
    """Operator: "Bu addım avadanlığa uyğun gəlmir"."""
    rec = get(rid)
    pid = None
    if file is not None and file.filename:
        pid = save_photo(rid, await file.read())
        rec.setdefault("photos", []).append({"id": pid, "step_no": step_no, "source": "operator", "t": time.time()})
    rec.setdefault("flags", []).append({"step_no": step_no, "note": note, "operator": operator, "photo": pid,
                                        "version": rec["version"], "t": time.time()})
    count = sum(1 for f in rec["flags"] if f["step_no"] == step_no)
    text = note.strip() or "Təlimat avadanlığa uyğun gəlmir"
    rec["questions"].append({"id": uuid.uuid4().hex[:8], "step_no": step_no, "kind": "operator_flag",
                             "field": "action", "question": f"Operator bildirir: «{text}». Addım necə olmalıdır?",
                             "photo": pid, "answer": None, "source": "operator", "asked_by": operator})
    rec["logs"].append({"t": time.time(), "operator": operator, "type": "flag", "step_no": step_no})
    save()
    emit(rid, "flag", "done", f"{ordinal(step_no)} addım uyğun gəlmir ({count} bildiriş), ustaya göndərildi")
    emit(rid, "system", "done", "Operator bildirişi qeydə alındı")
    return {"ok": True, "count": count}


# ---------------------------------------------------------------- səs (az-AZ neural səs)
# Sıra: 1) AZURE_SPEECH_KEY varsa Azure; 2) edge-tts (pulsuz Microsoft neural səsi, açar lazım deyil,
# internet lazımdır); 3) 204 -> brauzer öz səsi ilə oxuyur.
_edge_down_until = 0.0


def _azure_tts(text: str, path: Path) -> bool:
    key, region = os.getenv("AZURE_SPEECH_KEY"), os.getenv("AZURE_SPEECH_REGION", "westeurope")
    if not key:
        return False
    from xml.sax.saxutils import escape

    voice = os.getenv("AZURE_VOICE", "az-AZ-BanuNeural")
    ssml = (f"<speak version='1.0' xml:lang='az-AZ'><voice name='{voice}'>"
            f"<prosody rate='-10%'>{escape(text)}</prosody></voice></speak>")
    try:
        r = httpx.post(f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1",
                       headers={"Ocp-Apim-Subscription-Key": key, "Content-Type": "application/ssml+xml",
                                "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3"},
                       content=ssml.encode("utf-8"), timeout=20)
    except httpx.HTTPError:
        return False
    if r.status_code != 200:
        return False
    path.write_bytes(r.content)
    return True


async def _edge_tts(text: str, path: Path) -> bool:
    global _edge_down_until
    if os.getenv("TTS_MODE", "").lower() == "browser" or time.time() < _edge_down_until:
        return False
    try:
        import edge_tts
    except ImportError:
        return False
    tmp = path.with_suffix(".part")
    try:
        com = edge_tts.Communicate(text, os.getenv("EDGE_VOICE", "az-AZ-BanuNeural"),
                                   rate=os.getenv("EDGE_RATE", "-10%"))
        await asyncio.wait_for(com.save(str(tmp)), timeout=20)
        if tmp.exists() and tmp.stat().st_size > 1000:
            tmp.replace(path)
            return True
    except Exception as e:  # internet yoxdursa və s.
        print("edge-tts xətası:", repr(e))
        _edge_down_until = time.time() + 60  # bir dəqiqə brauzer səsinə keç, hər dəfə gözləməsin
    tmp.unlink(missing_ok=True)
    return False


def tts_engine() -> str:
    if os.getenv("AZURE_SPEECH_KEY"):
        return "azure"
    if os.getenv("TTS_MODE", "").lower() != "browser":
        try:
            import edge_tts  # noqa: F401
            return "edge"
        except ImportError:
            pass
    return "browser"


@app.get("/api/tts")
async def tts(text: str):
    text = text.strip()[:3000]
    if not text:
        return Response(status_code=204)
    engine = tts_engine()
    if engine == "browser":
        return Response(status_code=204)
    voice = os.getenv("AZURE_VOICE" if engine == "azure" else "EDGE_VOICE", "az-AZ-BanuNeural")
    path = TTS_CACHE / (hashlib.sha1(f"{engine}:{voice}:{text}".encode()).hexdigest() + ".mp3")
    if not path.exists():
        ok = await asyncio.to_thread(_azure_tts, text, path) if engine == "azure" else False
        if not ok:
            ok = await _edge_tts(text, path)
        if not ok:
            return Response(status_code=204)  # brauzer öz səsi ilə oxuyacaq
    return FileResponse(path, media_type="audio/mpeg")
