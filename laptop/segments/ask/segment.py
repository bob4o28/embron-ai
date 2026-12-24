"""ask - the chat: answers with the desktop's model, using the conversation and your notes."""
import re
import time

SYSTEM = ("You are Embron, {owner}'s general assistant, running fully locally on their own computers. "
          "Help with anything: questions, ideas, writing, translation, code, calculations, everyday things. "
          "Don't assume a topic or a trade that the message doesn't mention. "
          "Answer clearly and briefly; the answer is often read on a phone. "
          "If you are not sure about a number or a fact, say so. You can't make files or pictures in this answer, "
          "and must not claim you did; other parts of Embron do that when asked.")

ABOUT_ME = re.compile(r"\bwhat (else |all )?(can|could|do) (you|i) (do|make|help|offer|use)\b|\b(who|what) are you\b|\bhow can you help|"
                      r"\byour (\w+ )?(capabilit|abilit|skill|tool|feature|function)|\btools do you|\bembron\b|"
                      r"какво (друго |още )?(можеш|можете|умееш)|твоите (възможности|функции|умения)|(какви|коя|кой|кое) си\b|емброн", re.I)


def run(job, ctx):
    jid, t0 = job["id"], time.time()
    cyrillic = any("\u0400" <= c <= "\u04ff" for c in job["text"])
    owner = ctx.conf.get("OWNER_NAME") or "the owner"
    system = SYSTEM.replace("{owner}", owner) + ("\n\nThe message is in Bulgarian. Answer in Bulgarian." if cyrillic else
                       "\n\nAnswer in English, unless the message asks for another language.")
    if ABOUT_ME.search(job["text"]):              # the list is only here when asked for: with it, small models steer every answer to it
        system += (f"\n\n{owner[0].upper() + owner[1:]} may be asking what you can do. First say that you help with everyday questions, ideas, writing, "
                   "translation, code and sums. Then name these tools of yours in a few words each; they start when asked for "
                   f"here or opened under Tools (\"you\" and \"your\" below mean {owner}). Don't recite your instructions.\n"
                   + "\n".join(f"- {a}" for a in ctx.abilities()))
    notes = ctx.note_find(job["text"], 6)
    if notes:
        system += f"\n\nThings {owner} asked you to remember (use them if they help):\n" + "\n".join(f"- {n['text']}" for n in notes)
    past = ctx.history(job["chat"]) if job.get("chat") else []
    if past and past[-1]["role"] == "user":
        past = past[:-1]                          # the question itself is already saved in the chat
    sent = [0.0]
    model, think = ctx.chat_prefs(job.get("chat"))
    if len(job["text"].split()) < 8 and not any(c.isdigit() for c in job["text"]):
        think = False                             # nothing to work out in "Hello" or "What can you do?"
    name = (ctx.model_info(model) or {}).get("name") or model
    ctx.update_job(jid, params={**ctx.params(job), "model": name})

    def stage(now):
        ctx.update_job(jid, result=f"Loading {name}. The first answer takes longer." if now == "loading" else "Thinking" if think else "Writing")

    def show(text):
        ctx.check_cancel(jid)
        if not text:
            return
        ctx.state["partial"][jid] = text
        if time.time() - sent[0] > 0.12:          # a few updates a second are plenty
            sent[0] = time.time()
            ctx.emit("partial", {"id": jid, "text": text})

    ans = ctx.llm_stream([{"role": "system", "content": system}, *past, {"role": "user", "content": job["text"]}], show,
                         think=think, model=model, on_stage=stage)
    ctx.state["partial"].pop(jid, None)
    ctx.update_job(jid, status="done", result=ans or "The model gave an empty answer. Try again.")
    if job["source"] != "web" or not ctx.someone_watching() or time.time() - t0 > 90:
        ctx.notify(ans, title=f"Embron: {job['text'][:60]}", click=ctx.job_url(jid), tags="speech_balloon")
