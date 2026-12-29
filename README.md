# Saathi

Saathi is a voice-first agent that turns the chores you keep putting off into finished steps, in
your own Indian language.

Built for the Sarvam Year-End Hackathon, track "Resolution: Stop Procrastinating".

**Try it:** https://saathi-blue-delta.vercel.app, on a computer or a phone. Tap "Try it as a guest",
pick your language and say a chore. No account is needed.

Demo video, 1 minute 47 seconds: https://youtu.be/ozKzh492QZc

![Saathi on a phone, in three screens. A chore said in Hindi, with Saathi's answer. Its small steps, with a Start now button. The live talk that leads to the Passport Seva website.](screenshot.png)

## What it does

- **Say a chore.** Hold the mic and say "kal bijli ka bill bharna hai". Saathi notes the task with
  a real date and answers out loud in the language you picked.
- **Start small.** Every task comes with 2 to 4 tiny steps, and the first takes under 2 minutes.
- **Be led to the right place.** Tap Start now, or as a guest just wait, as your chore starts by
  itself. If Saathi needs to know your bank, your power company or your city, it asks. Then it opens
  the official website and talks you through the steps, one at a time. The mic stays on until you
  are done, so just say "ho gaya", or ask what you do not understand.
- **Photograph a bill.** Saathi reads the biller, the amount, the last date and the account number,
  and marks what you should check.
- **Get the words written.** Ask for a birthday wish or a complaint to the housing society. Saathi
  drafts it in your language, ready to hear, copy or share.
- **Hear what is left.** Tap the button or ask "aaj kya karna hai?". In about 20 seconds Saathi tells
  you what is due, the most urgent chore first, and the one small step to do now.
- **Tick it off by voice.** Say "bijli ka bill bhar diya" and that chore is marked done.
- **Be reminded.** Add to calendar gives you the chore as a calendar file, with a reminder at 9 AM on
  the last day.

Saathi never sends, pays or books anything. The last step is always yours.

You can speak any of 22 Indian languages, or mix one with English. The first time you sign in, Saathi
asks which language it should speak with you: Hindi, English, Bengali, Gujarati, Kannada, Malayalam,
Marathi, Odia, Punjabi, Tamil or Telugu. You can change it at the top of the page.

## Sarvam products used

| Need | Product |
|---|---|
| Hear the user | Saaras v4, code-mixed mode |
| Understand and plan | Sarvam 105B, JSON output |
| Talk live, sum up what is left, tick off chores | Sarvam 105B Conversations, JSON output |
| Read a bill | Sarvam Vision |
| Write casual messages | Mayura |
| Write formal letters | Sarvam Translate |
| Speak every reply | Bulbul v4 Flash, streamed |

One small thing is not Sarvam's: a free model on OpenRouter picks which websites a chore needs.

## How it works

The page (React) records while you hold the mic. The server (FastAPI) sends the recording to Saaras,
then runs a LangGraph agent: understand, plan, act, reply. One Sarvam 105B call returns a JSON plan,
and Pydantic checks it. A bad plan is asked for once more, and after that the chore is kept as a
plain note. Dates are worked out in code, in Indian time, never by the model.

**Websites.** The planner sums up what has to be looked up in a few English words, like "renew
passport". Those words, without any number, are all that OpenRouter gets. Its model picks from
[sites.csv](backend/sites.csv), a list of 246 official websites that were each opened and checked, so
it cannot make up an address. When no free model answers, the words of the chore are matched with the
list instead. If your bank or company is not in the list, Saathi says so and does not guess. To add
one, add a line to the file.

Home pages are crowded, so for common chores, like a phone recharge or an electricity bill in five states,
[pages.csv](backend/pages.csv) holds the very page and what is on it. Saathi then names the box to fill
in and the button to press.

**The live talk.** While a task is on, the page listens for speech itself and sends only what is said,
never silence. It is deaf while Saathi thinks or speaks, so Saathi does not answer its own voice.
Nothing said there is stored, and numbers of three or more digits are hidden before the language model
sees them, in case someone says an OTP aloud. In Chrome on a computer, a small Saathi window stays on
top of the website. In Firefox there is only the voice. On Android the voice goes on behind the
website, as long as Chrome is in front. iPhones cut the mic on another tab, so there the talk goes on
when you come back.

People sign up with an email and a password, or with Google, and see only their own tasks. Passwords
are stored as salted scrypt hashes, and ten wrong tries lock an account for 15 minutes. Saathi sends no
email yet, so it does not check that an address is yours and cannot reset a password.

A guest needs no account and leaves nothing behind. Their chores are deleted when they leave, or after
3 hours. The browser may not let a guest's chore open the website by itself, as nobody tapped for it.
Then there is a button.

**The reminder** is a calendar file (.ics). Its link works without a login, so that a phone can open it
in its calendar, but only for 10 minutes and at an address nobody can guess.

Recordings and photos are not kept. With an account, the text of a chore you say or photograph is, so
the same file is never paid for twice.

## Run it

You need Python 3.12, Node 22, a Sarvam API key and, for the websites, a free
[OpenRouter key](https://openrouter.ai/settings/keys).

```bash
cp .env.example .env          # then put your keys in .env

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

**Sign in with Google** is off until you give the server a Google client id:

1. Open [Clients](https://console.developers.google.com/auth/clients) in the Google Cloud console. If
   it asks, set up the app first: name `Saathi`, your email, audience **External**.
2. Click **Create client** and choose **Web application**. Add every address the page has as an
   **Authorized JavaScript origin**: `http://localhost`, `http://localhost:5173` and the public one.
   No redirect address is needed.
3. Put the client id, not the secret, in `.env` as `GOOGLE_CLIENT_ID` and restart the server. The
   button then appears on the sign-up and sign-in pages. Google may take some minutes to accept a new
   address.

## Test it

```bash
cd backend && python -m pytest
```

Tests never call Sarvam or OpenRouter and need no key.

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
6. In the **Variables** tab click **New Variable** and add `SARVAM_API_KEY` and `OPENROUTER_API_KEY`
   with your keys.
7. Click **Deploy**. The address appears in the **Deployments** tab. When
   `https://<the address>/usage` shows three numbers, the server is up.

If Railway says "Limited Trial", open [railway.com/verify](https://railway.com/verify). Until then it
may block the calls to Sarvam.

Later changes do not reach Railway by themselves. After a push, click the magnifier at the top right
of the project and choose **Deploy latest commit**. The server is away for a few seconds.

**The page**

1. On [vercel.com/new](https://vercel.com/new) click **Import** next to the repository.
2. Vercel finds two apps. Next to `frontend` click **Import single project**.
3. Under **Environment Variables** add `VITE_API_URL` with the Railway address, such as
   `https://saathi-production.up.railway.app`.
4. Click **Deploy**, open the address Vercel shows, and say a chore. From then on Vercel updates the
   page at every push.

**Accounts for testers**

Add `TEST_PASSWORD` on Railway, with a password of 8 characters or more, and click **Deploy**. The
server then keeps five accounts ready, `tester1@saathi.test` to `tester5@saathi.test`, all with that
password. They are not mailboxes. A new password signs every tester out.

**Keep an eye on credits**

All visitors together can use 100 estimated Sarvam credits in 24 hours. Then Saathi asks them to come
back tomorrow. To change the limit, set `DAILY_CREDITS` on Railway. `/usage` shows what is used.
