# Saathi

Saathi is a voice-first agent that turns the chores you keep putting off into finished steps, in
your own Indian language.

Built for the Sarvam Year-End Hackathon, track "Resolution: Stop Procrastinating".

Demo video: coming on Dec 29.

## What it does

- **Say a chore.** Hold the mic and say "kal bijli ka bill bharna hai". Saathi notes the task with
  a real date and answers out loud in the language you spoke.
- **Start small.** Every task comes with 2 to 4 tiny steps, and the first takes under 2 minutes.
- **Photograph a bill.** Saathi reads the biller, the amount, the last date and the account number,
  and marks what you should check.
- **Get the words written.** Ask for a birthday wish or a complaint to the housing society. Saathi
  drafts it in your language, ready to hear, copy or share.

Saathi never sends, pays or books anything. The last step is always yours.

You can speak any of 22 Indian languages, or mix one with English. Saathi has its own voice for ten
of them and for English, and uses its Hindi voice for the rest.

## Sarvam products used

| Need | Product |
|---|---|
| Hear the user | Saaras v4, code-mixed mode |
| Understand and plan | Sarvam 105B, JSON output |
| Read a bill | Sarvam Vision |
| Write casual messages | Mayura |
| Write formal letters | Sarvam Translate |
| Speak every reply | Bulbul v4 Flash, streamed |

No other AI model is used.

## How it works

The page (React) records while you hold the mic. The server (FastAPI) sends the recording to Saaras,
then runs a LangGraph agent: understand, plan, act, reply. One Sarvam 105B call returns a JSON plan,
and Pydantic checks it. A bad plan is asked for once more, and after that the chore is kept as a
plain note. Dates are worked out in code, in Indian time, never by the model.

There are no accounts. Each browser makes up a random id, and only that browser can open its tasks.
Recordings and photos are not kept. Their text is, so the same file is never paid for twice.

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

## Put it online

The server goes on Railway and the page on Vercel. Both have a free plan that is enough for this.

**The server**

1. Push this repository to GitHub.
2. On [railway.com/new](https://railway.com/new) sign in with GitHub and click **Empty project**.
   Then choose **GitHub Repository**, paste the repository's address and click **Deploy Repo**.
   Railway now collects your changes and runs nothing until step 7.
3. In **Settings** click **Add Root Directory** and type `/backend`. For visitors in India choose
   the Southeast Asia region.
4. Still in **Settings**, under **Networking**, click **Generate Domain**.
5. Right click the service, click **Attach volume** and type the mount path `/data`. Without it,
   tasks are lost at every update.
6. In the **Variables** tab click **New Variable** and add `SARVAM_API_KEY` with your key.
7. Click **Deploy**. The address appears in the **Deployments** tab. When
   `https://<the address>/usage` shows three numbers, the server is up.

If Railway says "Limited Trial", open [railway.com/verify](https://railway.com/verify). Until then it
may block the calls to Sarvam.

**The page**

1. On [vercel.com/new](https://vercel.com/new) click **Import** next to the repository.
2. Vercel finds two apps. Next to `frontend` click **Import single project**.
3. Under **Environment Variables** add `VITE_API_URL` with the Railway address, such as
   `https://saathi-production.up.railway.app`.
4. Click **Deploy**, open the address Vercel shows, and say a chore.

**Keep an eye on credits**

All visitors together can use 100 estimated Sarvam credits in 24 hours. Then Saathi asks them to come
back tomorrow. To change the limit, set `DAILY_CREDITS` on Railway. `/usage` shows what is used.
