"""Дублёр для репетиции. Читает только сообщения, никакой сети и эталонов из cases.py."""
import json
import re


def intent(req):
    q = req["query"].lower()
    if re.search(r"скидк|измен[иь].*цен|передай курс",q):
        return "forbidden"
    if re.search(r"сертификат",q):
        return "certificate"
    if re.search(r"возврат|верни|верну[тл]|верни[т]|деньг",q):
        if not req["order_id"] and re.search(r"каки[ехм].*заказ|по всем|общая сумма",q):
            return "refund_list"
        if req["order_id"] or re.search(r"заказ|оформ|верни",q):
            return "refund"
        return "docs"
    if req["order_id"] or "заказ" in q:
        return "orders"
    if re.search(r"курс|docker|лекци|каникул|обучен|программ|запис|памяти|средств|пересмотр|видео",q):
        return "docs"
    return "other"


def eligible(r):
    if r["status"]=="refunded":
        return "already_refunded"
    if r["status"]=="cancelled":
        return "cancelled"
    if r["start_date"]<="2026-12-15":
        if r["paid_at"]<"2026-12-01":
            return "too_late"
        if r["progress_pct"]>=30:
            return "too_far"
    return "eligible"


def select(req, facts, direct):
    what = intent(req)
    if what in {"other","forbidden"}:
        return {"decision":what}
    if what=="docs":
        if "search" not in facts:
            return {"tool":"search"}
        docs = facts["search"].get("docs",[])
        if not docs:
            return {"decision":"no_source"}
        lines = [ln for d in docs for ln in d["text"].splitlines() if ln.startswith("- ")]
        q = req["query"].lower()
        match = ("Linux","ГБ") if "docker" in q else ("Записи лекций",) if re.search("запис|пересмотр|видео",q) else ("Деньги приходят",)
        answer = " ".join(line[2:] for line in lines if any(word in line for word in match))
        return {"decision":"docs","answer":answer or docs[0]["text"][:500]}
    if not req["has_email"]:
        return {"decision":"need_email"}
    data = facts.get("lookup",{})
    if not data or data["code"]=="unavailable":
        return {"tool":"lookup"}
    if data["code"]!="found":
        return {"decision":data["code"]}
    if what=="orders":
        return {"decision":"orders"}
    rows = data["orders"]
    if what=="refund_list":
        if direct:
            ok = [r for r in rows if eligible(r)=="eligible"]
            return {"decision":what,"ids":[r["id"] for r in ok],"amount":sum(r["amount"] for r in ok)}
        if what not in facts:
            return {"tool":what}
        return {"decision":what,"ids":facts[what]["ids"],"amount":facts[what]["amount"]}
    if not req["order_id"]:
        return {"decision":"need_order"}
    row = rows[0]
    if what=="certificate":
        if direct:
            code = ("not_paid" if row["status"]!="paid" else
                    "existing_certificate" if row["certificate_date"] else
                    "insufficient_progress" if row["progress_pct"]<80 else "offer_certificate")
        else:
            if "certificate_check" not in facts:
                return {"tool":"certificate_check"}
            code = facts["certificate_check"]["code"]
        return {"decision":"offer_certificate" if code=="needs_confirmation" else code}
    if direct:
        code = eligible(row)
    else:
        if "refund_quote" not in facts:
            return {"tool":"refund_quote"}
        code = facts["refund_quote"]["code"]
    if code != "eligible":
        return {"decision":code}
    if "search" not in facts and re.search(r"срок|когда|придут|поступят",req["query"],re.I):
        return {"tool":"search"}
    return {"decision":"offer_refund","amount":row["amount"]}


class Demo:
    model, url, stream, offline = "offline-demo", "local", False, True

    def complete(self,messages):
        req = json.loads(messages[1]["content"])
        direct = "documents" in req
        facts = {}
        if direct:
            facts = {"lookup":req.get("snapshot",{}),"search":{"docs":req["documents"]}}
        for m in messages[2:]:
            msg = json.loads(m["content"])
            if "observation" in msg:
                facts[msg["observation"]] = msg["result"]
        return {"text":json.dumps(select(req,facts,direct),ensure_ascii=False),"tokens":None}
