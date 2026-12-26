# Saathi

Say a chore in your own language. Saathi writes it down and says it back.

Built for the Sarvam Year-End Hackathon, Stop Procrastinating track.

## Run it

You need Python 3.12, Node 22 and a Sarvam API key.

```bash
cp .env.example .env          # then put your key in .env

cd backend
python3.12 -m venv .venv
source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m scripts.smoke       # calls each Sarvam product once, about 1.5 rupees
uvicorn main:app --reload
```

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. Browsers allow the microphone only on localhost or
HTTPS, so opening the page from a phone over plain HTTP will not record.

## Test it

```bash
cd backend && python -m pytest
```

Tests never call Sarvam and need no key.
