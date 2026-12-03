# Setup and deploy

## Run it on your computer

You need **Python 3.10 or newer** ([download](https://www.python.org/downloads/); on Windows tick "Add Python to PATH" during install).

1. Unzip the folder and open a terminal **inside** it (Windows: open the folder, type `cmd` in the address bar, press Enter).
2. (Optional but cleaner) create a virtual environment:
   ```bash
   python -m venv .venv
   # Windows:
   .venv\Scripts\activate
   # Mac/Linux:
   source .venv/bin/activate
   ```
3. Install the packages:
   ```bash
   pip install -r requirements.txt
   ```
4. Start the app:
   ```bash
   streamlit run app.py
   ```
5. Your browser opens at http://localhost:8501. Upload PDFs, or click **"Or try the sample bills"**.

Stop it with `Ctrl + C` in the terminal.

---

## Put it online (Streamlit Community Cloud, free)

**Step 1: Push the code to GitHub**

1. Create a free account at https://github.com and click **New repository**. Name it e.g. `electricity-bill-analyzer`, keep it **Public**, don't add a README (we have one). Click **Create repository**.
2. In the terminal, inside the project folder:
   ```bash
   git init
   git add .
   git commit -m "Electricity bill analyzer"
   git branch -M main
   git remote add origin https://github.com/YOUR-USERNAME/electricity-bill-analyzer.git
   git push -u origin main
   ```
   (No git? Install it from https://git-scm.com, or on the GitHub repo page use **Add file → Upload files** and drag in everything, including the `sample_bills` and `.streamlit` folders.)

**Step 2: Deploy**

1. Go to https://share.streamlit.io and **sign in with GitHub**.
2. Click **Create app** → **Deploy a public app from GitHub**.
3. Pick your repository, branch `main`, main file path `app.py`.
4. (Optional) choose a nice URL under **App URL**.
5. Click **Deploy**. The first build takes 2–3 minutes. You get a link like `https://your-app.streamlit.app`; that's the live link to share.

Every `git push` to `main` updates the live app automatically within a minute. That's handy for the live-change part of the call.

**Step 3 (optional): turn on the AI fallback**

Only needed if you want AI to fill fields the regex misses on unusual bills.

- **Online:** in your app on share.streamlit.io → **⋮ → Settings → Secrets**, paste:
  ```toml
  ANTHROPIC_API_KEY = "your-key"
  ```
- **Locally:** copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and paste your key. (`secrets.toml` is in `.gitignore`, so it never gets pushed.)

Get a key at https://console.anthropic.com. Without a key the app simply shows "Could not read: …" for missing fields.

---

