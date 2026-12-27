# Front Desk

A receptionist chatbot for small businesses. It answers from the business's own documents, books visits into real free times, and asks a person when it isn't sure. The demo is set in a made-up dental clinic, Marigold Dental.

**What makes it different**

- **Answers have a source.** Each one links to the section it came from.
- **It admits what it doesn't know.** The question goes to the clinic, the patient gets the answer in the chat, and the next person who asks gets it straight away.
- **Bookings are code, not AI.** A database rule makes double booking impossible.
- **Safety comes first.** Emergencies and medical questions are caught before any search or AI model runs.
- **English, Hindi and Hinglish.**

## Run it

```
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000. No keys needed.

## How a message is handled

1. `safety.py`: emergencies get "call 112". Requests for medical advice go to the team.
2. `booking.py`: if a booking is in progress, take the next detail.
3. `knowledge.py`: find the best section with BM25 search, and measure how much of the question it covers.
4. `llm.py`, only when a Gemini key is set: write a natural answer from those sections. It is thrown away if it names no valid source or contains a number that isn't in the documents.
5. Not covered well enough? Offer close topics, or ask the team.

**Without a key there is no AI model involved.** It is word search plus the clinic's own sentences. Set `GEMINI_API_KEY` for natural wording and better understanding.

## How well does it work?

`python evals/run.py` runs 142 questions. Two sets were written *after* the rules, and the first run on each is the fair number:

| Set | Right first time | Unknown, medical, emergency or booking handled correctly |
|---|---|---|
| First new set | 53 of 65 | 24 of 25 |
| Second new set | 42 of 52 | 20 of 20 |

Nearly all the misses were "I don't know" when an answer existed. One answer gave a neighbouring topic, and one emergency phrase was missed, then fixed. Both sets were then used to improve it, so today's higher score isn't a fair test. All of this is without Gemini, whose live answers have not been measured.

`python -m pytest tests` runs 23 tests. The Gemini tests use a stand-in server.

## Settings

| Variable | What it does |
|---|---|
| `GEMINI_API_KEY` | Turns on AI-written answers |
| `GEMINI_MODEL` | Default `gemini-3.5-flash` |
| `OWNER_PASSWORD` | Switches from demo to live: one shared desk, behind this password |
| `ALLOWED_SITES` | Sites that may embed the chat, e.g. `https://example.com` |
| `DATABASE` | Path to the SQLite file |

## Use it for a real business

Replace the files in `kb/`, the services and hours in `booking.py`, and the name in `assistant.py`, `templates/` and `static/chat.js`. Set `OWNER_PASSWORD`. Then add the chat to their site:

```html
<script src="https://YOUR-APP/static/widget.js" defer></script>
```

Use a host with a permanent disk. Free Render loses the database on every restart, which is fine for a demo only.

## Limits

The emergency check is a list of patterns and will miss some wording, so it is not a medical safety device. It doesn't send SMS or WhatsApp messages. One clinic calendar, one-hour slots.
