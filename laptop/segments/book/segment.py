"""book - ask about the books you loaded into LightRAG on the desktop.

  book <question>       e.g. book what does chapter 3 say about annealing between spinning passes?
"""


def run(job, ctx):
    ctx.desktop_task(job, {"type": "book", "question": job["text"]}, tags="books")
