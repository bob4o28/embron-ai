# Segments: how Embron grows

Embron is the platform. It has the web app, the job queue, the chat, phone messages, files, waking the desktop and live progress. A **segment** is one thing it can do (CAD parts, pictures, home lab ...), in one folder. A segment gets its own page, form, job history, home-screen card and settings without touching the core.

## Make one

On the laptop:

```
sudo -u embron python3 /opt/embron/embron.py --new laser "Laser cutter"
sudo nano /srv/embron/segments/laser/segment.json
sudo nano /srv/embron/segments/laser/segment.py
sudo -u embron python3 /opt/embron/embron.py --check
sudo systemctl restart embron
```

It then shows up in the app. Your segments live in `/srv/embron/segments`, and updating Embron never touches them. A folder there with the same id as one from the kit replaces it. If a segment has a mistake, Embron starts without it and says why under Tools.

A segment is Python code that runs on the laptop with Embron's rights. Only add ones you wrote or read.

## segment.json

| Key | What it does |
|---|---|
| `id`, `name`, `about`, `order` | Folder name, name in the menu, one sentence, place in the menu |
| `needs` | `["desktop"]` = wake the Windows PC first, one job at a time on the GPU. `[]` = runs on the laptop |
| `worker_task` | Run this task on the desktop worker with the form's values. No Python needed on the laptop |
| `commands` | First words that send a message here: `laser cut 3 mm plate` |
| `route` | One line for the chat model: what kind of message belongs here |
| `hints` | A pattern (regular expression) with the words that can mean this segment, in every language you use. When a message has none of them, the chat answers about a second sooner. Without `hints` the model is always asked |
| `actions` | Forms on the segment's page: `id`, `label`, `fields` |
| `job_actions` | Buttons and forms on a finished job (Run again, Change this part) |
| `settings` | Fields shown under Settings: `key`, `label`, `type`, `default`, `help` |
| `help` | Lines for the help message |
| `hidden` | `true` = no page in the menu |

Field types: `text`, `long`, `number` (with `unit`), `choice` (with `options`, `"style": "buttons"`), `switch`, `files` (with `accept`), `hidden`. Each has `name` and `label`, and can have `required`, `default`, `placeholder`, `help`, `examples`.

## segment.py

All functions are optional. `job` is a dict with `id`, `text`, `status`, `source` and `chat`.

| Function | When it runs |
|---|---|
| `run(job, ctx)` | The queued work |
| `instant(text, ctx, source)` | Every chat or phone message, before the queue. Return an answer, or `None` to pass |
| `prepare(action, params, job, ctx)` | Turns a form into `(request text, params)` |
| `follow_up(prev, text, ctx)` | In a chat, "make it bigger" after one of your jobs becomes a full request. Return the text, or `(text, params)` |
| `api(method, path, body, ctx)` | Data for your own screen, at `/api/s/<id>/x/<path>` |
| `card(ctx)` | A card on the home screen: `{"title": ..., "lines": [[left, right], ...]}`. Add `"marks": [8.5, 17]` (hours of the day) to put dots on the 24-hour dial |
| `briefing(ctx, lang)` | A list of short sentences for the spoken briefing, in `"en"` or `"bg"`. Return `None` when there is nothing to say |
| `about(ctx)` | A list of short English sentences about how your segment is now ("The last backup was at 3:00."). Embron uses them when somebody asks about Embron itself. The name, `about`, `help` and short settings from `segment.json` are used without this |
| `is_mine(text)` | `True` when a message can only be meant for this segment, so nothing has to sort it first |
| `background(ctx)` | Its own thread from the start: watchers, timers |
| `setup(ctx)` | Once at the start: create a table, check a setting |

What `ctx` gives you:

- **Work:** `job_log(id, [lines])` (live; `2/5` in a line moves the bar), `update_job(id, status=, result=, files=, facts=)`, `job_dir(id)` for result files, `check_cancel(id)` inside long loops, `add_job(text)`, `params(job)`
- **Desktop:** `ensure_desktop(id)` wakes it, `desktop_task(job, {"type": "slow-hello", ...})` runs a worker task and follows it to the end
- **The model:** `llm(messages, schema=None, model=None)`, `llm_stream(messages, on_text, think=False, model=None)`. Without `model` it is the one from Settings. `chat_prefs(job["chat"])` gives the model and "think" picked in a chat
- **Asking first:** `ask(id, action)` puts a form on one finished job, made while it ran: `{"id", "label", "title", "fields"}` as in `segment.json`. What the person sends goes to `prepare`. A number with `"warn": "text"` gets an orange box. `drawing/segment.py` uses it
- **Memory:** `get(key)` and `set(key, value)` private to the segment, `note_find(words)`, `note_add(text)`, `history(chat)`, `sql(query, args)`
- **Phone:** `tell_phone(id)` when a job ends, `notify(text, title=)`
- **Settings:** `conf["MY_KEY"]`

What a segment keeps with `set` or in its own tables is in the nightly backup. Files it writes itself are not.

Pictures, `.stl` files and text files among the results get their own viewer in the app.

## Heavy work on the Windows PC

Add a file to `%USERPROFILE%\CadForge\app\runners` with a `TYPE` and a `run(params, outdir, log, conf)` function (copy `_example.py` there). Restart the worker in PowerShell:

```
Stop-ScheduledTask "CadForge worker"; Start-ScheduledTask "CadForge worker"
```

Then put that `TYPE` in `worker_task`. The desktop does one job at a time, so two segments never fight over the GPU.

## Your own screen

Add `ui.js` when a form and a list aren't enough. It exports one function that fills the page:

```js
export default async function (el, { lib: { h, fill }, api }) {
  const d = await api('now');                    // your api() function above
  fill(el, h('h2', {}, d.title), h('p', {}, d.text));
}
```

`home/ui.js` and `schedule/ui.js` are good ones to copy. Put an `icon.svg` in the folder for the menu.
