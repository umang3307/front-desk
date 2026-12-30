# Front Desk

![The clinic's website with the chat, and the diary it fills](docs/preview.png)

A receptionist chatbot for small businesses. Patients write the way they normally do, in English, Hindi or Hinglish. It answers from the business's own information, books, moves and cancels visits in a real diary with a column for each dentist, reminds people the day before, and asks a person when it isn't sure.

The demo is set in a made-up dental clinic. There are two screens: the clinic's website with the chat (`/`), and the clinic's own screen (`/desk`) with the diary, open questions, chats and the text the chat uses. Reception can add a visit for somebody who phoned, block a time, move or cancel a visit and send a reminder. A patient who booked by chat is told there.

## What it copes with

| A patient types | What happens |
|---|---|
| `kal 5 baje aana hai cleaning ke liye` | Offers tomorrow at 5 pm and asks for a name |
| `cleaning tomorrow 5pm, Asha Verma 98765 43210` | One confirmation, done |
| `how much for cleaning and do u have parking` | Gives the price, and says it doesn't know about parking |
| `sorry can we do 6 pm instead` | Moves the visit once they confirm |
| `monday 11 with dr kabir` | Books that dentist, or says when he is free |
| `yes pls. will it hurt?` | Books, and answers the question |
| `ok let me ask my husband` | Books nothing, and waits |
| `my tooth is killing me` | Offers the first free check-up, and says when to call 112 |
| `are you open on 26 january` | "No, we're closed", worked out from the same hours the diary uses |

When reception answers a question, the patient gets the reply. With one tick, the next person who asks gets it straight away. Medical, personal and angry messages are only ever answered privately, and a possible emergency goes to the top of reception's list in red. A price changed once changes in every language, the price list and the website. Reception can add walk-ins, block an hour or a whole day, and move, cancel or remind; the patient hears about it in their chat.

## Run it

```
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000. No keys needed.

## How a message is handled

1. `safety.py`: emergencies get "call 112" and the clinic's number, and a tooth that came out gets "call us now". Requests for medicine or a diagnosis go to the team.
2. `mind.py` and `llm.py`, only with a Gemini key: the AI reads the message, works out what the patient means in their own words, and answers from the clinic's text. `listening.py` acts on that.
3. `booking.py` and `diary.py`: treatment, dentist, day, time, name and number. Plain code, so a booking is never improvised, and a database rule makes double booking impossible.
4. `consent.py`: nothing is booked, moved or cancelled without a clear yes to exactly what was shown. The whole message has to be a known way of saying yes, and any detail in it has to match. "Haan kal 3 baje theek hai" books a visit at three. "Yes at 5" and "ok let me ask my husband" don't.
5. `assistant.py` and `knowledge.py`: without the AI, or when it is busy, these find the page that answers a question and measure how much of it the page covers. Too little, and the chat says so.

The AI describes and the code decides:

- It can't book, move or cancel.
- For every answer it has to copy out the sentence it relied on. If that sentence isn't in the clinic's text, the answer is thrown away.
- It may put that sentence in its own order, but not add to it. An answer with a word or number the clinic's sentence doesn't have ("₹900 per tooth", "your child can come alone") is replaced by the clinic's sentence itself, in the patient's language: English, Hindi or Hinglish.
- For small talk it only names the mood. The friendly line is one of ours, from `words.py`.
- If one model is slow, busy or out of quota, the next takes over, and then the rules. The patient never sees an error.

**Without a key there is no AI model involved.** It is rules, word search and the clinic's own sentences.

## How well does it work?

**With Gemini:** `python evals/live.py` sends 98 messages, typed the way patients type, to the live model. The checks were written before the first run. That run got **87 of 98**. Four of the 11 misses were the checker overlooking time buttons. The rest were real, and one was serious: the chat said Sundays cost nothing extra, which the clinic never wrote. That is why every answer now needs its sentence. After the fixes and that stricter rule it got 94, then 97, and the version here gets 95. One of those last three misses was a right answer in words the check didn't expect ("we keep our usual hours"). Every other miss in the runs of 94, 97 and 95 was "I don't know that one, shall I ask the team?", never a wrong answer. Those later runs aren't a fair test any more, because the code was tuned on the first. In the last run replies took 1.2 seconds in the middle, and 2.8 for the slowest one in twenty.

**Without Gemini:** `python evals/run.py` runs 142 questions. Two sets were written *after* the rules, and the first run on each is the fair number:

| Set | Right first time | Unknown, medical, emergency or booking handled correctly |
|---|---|---|
| First new set | 53 of 65 | 24 of 25 |
| Second new set | 42 of 52 | 20 of 20 |

Nearly all the misses were "I don't know" when an answer existed.

`python -m pytest tests` runs 275 tests. They include a set where the AI is wrong on purpose and says "yes" to everything, and about 200 ways of not quite saying yes. Gemini, Telegram and WhatsApp have also been tried for real: a visit has been booked from start to finish on both apps, on WhatsApp with Meta's test number.

## Settings

| Variable | What it does |
|---|---|
| `CLINIC_PHONE` | The number shown on the site, in the chat and in emergencies. The demo number can't belong to anybody |
| `GEMINI_API_KEY` | Turns the AI on. `GEMINI_MODEL` is a list, tried in order: `gemini-3.5-flash-lite,gemini-3.1-flash-lite`. `GEMINI_DAILY_LIMIT` (900) and `GEMINI_VISITOR_LIMIT` (60 a day each) protect the free quota, which was 500 a day per model in December 2026 |
| `TELEGRAM_BOT_TOKEN` | Telegram. Get it from @BotFather. The web address is found automatically on Render; elsewhere set `PUBLIC_URL` |
| `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_ID`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_NUMBER` | WhatsApp, through Meta's official Cloud API. In Meta's dashboard set the webhook to `https://YOUR-APP/hooks/whatsapp` and subscribe to `messages` |
| `OWNER_PASSWORD` | Switches from demo to live: one shared desk, behind this password |
| `ALLOWED_SITES` | Sites that may embed the chat, e.g. `https://example.com` |
| `DATABASE` | Path to the SQLite file |
| `REMINDERS` | `0` turns off the reminders that go out in the 24 hours before a visit, between 9 am and 8 pm |
| `SAMPLE_DATA` | `0` starts the demo with an empty diary |

`/healthz` shows what is switched on, and for Gemini and Telegram whether it is really working.

## Use it for a real business

Change the files in `kb/`, the dentists, services, hours and closed days in `booking.py`, the name in `words.py` and `templates/`, and set `OWNER_PASSWORD`. The clinic can edit answers and prices itself under "What the chat says". Then add the chat to their site:

```html
<script src="https://YOUR-APP/static/widget.js" defer></script>
```

Use a host with a permanent disk. Free Render loses the database on every restart, which is fine for a demo only.

## Limits

The emergency check is a list of patterns and will miss some wording, so it is not a medical safety device. Without Gemini, unusual wording ends in "I don't know". Every visit takes a one-hour slot. Reminders go out by chat and Telegram; on WhatsApp, Meta only allows them more than 24 hours after the patient's last message if you have an approved template, which isn't built in. No answer checker is perfect, so read the chats now and then.
