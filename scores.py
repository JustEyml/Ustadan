"""Xal sistemi, profillər və KPI-lar. Xallar ayrıca saxlanılmır: hər dəfə təlimatların tarixçəsindən hesablanır,
ona görə həmişə real fəaliyyətə uyğundur."""
import os
import time

# ---------------------------------------------------------------- xal cədvəli
MASTER_POINTS = {
    "approved": (50, "Təlimat təsdiqləndi"),
    "gap_answer": (10, "Agentin sualına cavab"),
    "fix": (20, "Foto ziddiyyəti / operator bildirişi həll edildi"),
    "operator_answer": (15, "Operatorun sualına cavab"),
    "trained": (5, "Operator onun təlimatı ilə attestasiyadan keçdi"),
    "auto_answer": (2, "Təlimat operatorun sualını ustasız cavablandırdı"),
}
OPERATOR_POINTS = {
    "passed": (30, "Attestasiyadan keçdi"),
    "step": (2, "Addım icra edildi"),
    "flag": (10, "Uyğunsuzluq bildirdi"),
    "flag_fixed": (10, "Bildirişi təlimatı düzəltdi"),
    "ask": (3, "Sual verdi"),
}
POINT_RULES = {"master": [{"key": k, "points": p, "label": l} for k, (p, l) in MASTER_POINTS.items()],
               "operator": [{"key": k, "points": p, "label": l} for k, (p, l) in OPERATOR_POINTS.items()]}

LEVELS = [(0, "Yeni"), (100, "Bacarıqlı"), (250, "Təcrübəli"), (500, "Mentor"), (900, "Ustad")]


def level(points: int) -> dict:
    name, floor, nxt = LEVELS[0][1], 0, None
    for i, (p, n) in enumerate(LEVELS):
        if points >= p:
            name, floor = n, p
            nxt = LEVELS[i + 1][0] if i + 1 < len(LEVELS) else None
    return {"name": name, "next": nxt, "progress": 100 if nxt is None else round(100 * (points - floor) / (nxt - floor))}


# ---------------------------------------------------------------- hesablama
def _person(name, role):
    return {"name": name, "role": role, "points": 0, "breakdown": {}, "activity": [],
            "instructions": [], "trainings": {}, "stats": {}}


def _add(p, key, table, n=1, t=None, text=None):
    pts, label = table[key]
    if n <= 0:
        return
    p["points"] += pts * n
    b = p["breakdown"].setdefault(key, {"label": label, "count": 0, "points": 0})
    b["count"] += n
    b["points"] += pts * n
    if text:
        p["activity"].append({"t": t or 0, "text": text, "points": pts * n})


def compute(store: dict) -> dict:
    records = [r for r in store.values() if r.get("instruction")]
    masters: dict[str, dict] = {}
    ops: dict[str, dict] = {}

    def M(n):
        return masters.setdefault(n, _person(n, "master"))

    def O(n):
        return ops.setdefault(n, _person(n, "operator"))

    for r in records:
        ins = r.get("instruction") or {}
        title = ins.get("title") or "Adsız təlimat"
        author = r.get("author") or "Usta"
        logs = r.get("logs", [])
        m = M(author)
        trained = {lg["operator"] for lg in logs if lg.get("type") == "quiz" and lg.get("passed")}
        viewers = {lg["operator"] for lg in logs if lg.get("type") in ("view", "quiz", "step", "ask")}
        auto = sum(1 for lg in logs if lg.get("type") == "ask" and lg.get("answerable"))
        steps_done = sum(1 for lg in logs if lg.get("type") == "step")
        flags = sum(1 for lg in logs if lg.get("type") == "flag")
        m["instructions"].append({"id": r["id"], "title": title, "version": r.get("version", 1),
                                  "status": r.get("status"), "completeness": r.get("completeness"),
                                  "operators": len(viewers), "trained": len(trained), "auto_answers": auto,
                                  "steps_done": steps_done, "flags": flags, "seed": r.get("seed", False),
                                  "created": r.get("created")})
        if r.get("approved_at"):
            _add(m, "approved", MASTER_POINTS, t=r.get("approved_at") or r.get("created"),
                 text=f"«{title}» təsdiqləndi")
        for q in r.get("questions", []):
            if not q.get("answer"):
                continue
            who = M(q.get("answered_by") or author)
            t = q.get("answered_at")
            if q.get("kind") in ("photo_mismatch", "operator_flag"):
                _add(who, "fix", MASTER_POINTS, t=t, text=f"«{title}»: ziddiyyət həll edildi")
                if q.get("kind") == "operator_flag" and q.get("asked_by"):
                    _add(O(q["asked_by"]), "flag_fixed", OPERATOR_POINTS, t=t,
                         text=f"«{title}»: bildirişiniz təlimatı düzəltdi")
            elif q.get("source") == "operator":
                _add(who, "operator_answer", MASTER_POINTS, t=t, text=f"«{title}»: operatorun sualına cavab")
            else:
                _add(who, "gap_answer", MASTER_POINTS)
        _add(m, "trained", MASTER_POINTS, len(trained))
        _add(m, "auto_answer", MASTER_POINTS, auto)

        # operatorlar
        for lg in sorted(logs, key=lambda x: x.get("t", 0)):
            name = lg.get("operator") or "Operator"
            o = O(name)
            tr = o["trainings"].setdefault(r["id"], {"id": r["id"], "title": title, "author": author,
                                                       "best": 0, "attempts": 0, "passed": False,
                                                       "steps": 0, "passed_at": None})
            typ = lg.get("type")
            if typ == "quiz":
                tr["attempts"] += 1
                tr["best"] = max(tr["best"], lg.get("score", 0))
                if lg.get("passed") and not tr["passed"]:
                    tr["passed"], tr["passed_at"] = True, lg.get("t")
                    _add(o, "passed", OPERATOR_POINTS, t=lg.get("t"), text=f"«{title}» attestasiyası keçildi")
            elif typ == "step":
                tr["steps"] += 1
                _add(o, "step", OPERATOR_POINTS)
            elif typ == "flag":
                _add(o, "flag", OPERATOR_POINTS, t=lg.get("t"), text=f"«{title}»: uyğunsuzluq bildirildi")
            elif typ == "ask":
                _add(o, "ask", OPERATOR_POINTS)

    for m in masters.values():
        ins = m["instructions"]
        m["stats"] = {"instructions": len(ins), "approved": sum(1 for i in ins if i["status"] == "approved"),
                      "operators": sum(i["operators"] for i in ins), "trained": sum(i["trained"] for i in ins),
                      "auto_answers": sum(i["auto_answers"] for i in ins),
                      "fixes": m["breakdown"].get("fix", {}).get("count", 0)}
    for o in ops.values():
        trs = list(o["trainings"].values())
        o["trainings"] = sorted(trs, key=lambda x: -(x["passed_at"] or 0))
        passed = [t for t in trs if t["passed"]]
        o["stats"] = {"passed": len(passed), "started": len(trs), "steps": sum(t["steps"] for t in trs),
                      "avg_score": round(sum(t["best"] for t in trs) / len(trs)) if trs else 0,
                      "flags": o["breakdown"].get("flag", {}).get("count", 0)}
    for p in list(masters.values()) + list(ops.values()):
        p["level"] = level(p["points"])
        p["activity"] = sorted(p["activity"], key=lambda a: -a["t"])[:12]

    ms = sorted(masters.values(), key=lambda p: -p["points"])
    os_ = sorted(ops.values(), key=lambda p: -p["points"])
    all_ins = [i for m in ms for i in m["instructions"]]
    kpi = {
        "instructions": len(all_ins),
        "approved": sum(1 for i in all_ins if i["status"] == "approved"),
        "masters": len(ms),
        "operators": len(os_),
        "trained": sum(o["stats"]["passed"] for o in os_),
        "auto_answers": sum(i["auto_answers"] for i in all_ins),
        "fixes": sum(m["stats"]["fixes"] for m in ms),
        # hər avtomatik cavab ustanın ~10 dəqiqəsinə qənaət edir (zəng, yerə gəlmək, izah)
        "hours_saved": round(sum(i["auto_answers"] for i in all_ins) * 10 / 60, 1),
    }
    return {"kpi": kpi, "masters": ms, "operators": os_, "rules": POINT_RULES,
            "seeded": any(r.get("seed") for r in records)}
