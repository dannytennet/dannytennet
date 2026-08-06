# Deploy to Firebase Hosting — all from your iPhone 📱

You don't need a computer or any command line. You do this **once**; after that,
every update deploys automatically.

**How it works:** the repo has a GitHub Action that deploys the app to Firebase
whenever it changes. You just need to (A) make a free Firebase project, (B) grab a
"deploy key", and (C) paste that key into GitHub. Then it runs itself.

> 💡 In Safari, tap **“aA”** in the address bar → **Request Desktop Website** on the
> Firebase, Google Cloud, and GitHub pages below — the menus are much easier to reach.

When you're done, your app will be live at:
```
https://YOUR-PROJECT-ID.web.app/
```

---

## A · Create a free Firebase project  (~2 min)

1. Go to **firebase.google.com** → sign in with your Google account → **Go to console**.
2. Tap **Create a project** (or **Add project**).
3. Name it something like `rivals-cd` → Continue.
4. Google Analytics: you can **turn it off** (not needed) → **Create project** → wait → **Continue**.
5. Write down your **Project ID** — it's under the project name, looks like
   `rivals-cd-4f8a2`. (Not the display name — the *ID*.) You'll paste it in step C.

---

## B · Get the "deploy key" (service account JSON)  (~3 min — the fiddly bit)

1. Go to **console.cloud.google.com** (same Google account). At the top, make sure your
   new project is selected.
2. Open the menu **☰ → IAM & Admin → Service accounts**.
3. You should see one named **`firebase-adminsdk-…@YOUR-PROJECT-ID.iam.gserviceaccount.com`**
   (Firebase created it for you). Tap it.
   - *If there isn't one:* tap **Create service account**, name it `github-deploy`,
     **Create and continue**, add the role **Firebase Hosting Admin**, then **Done**, and tap it.
4. Open the **Keys** tab → **Add key → Create new key → JSON → Create**.
   A file downloads to your **Files** app. **Keep it private — it's like a password.**
5. Open the **Files** app → tap the downloaded `.json` file so it opens as text →
   **tap and hold → Select All → Copy**.

---

## C · Paste the key into GitHub  (~2 min)

1. Go to **github.com** → your repo **`dannytennet/dannytennet`** → **Settings**
   (use Request Desktop Website if you don't see the Settings tab).
2. Left menu: **Secrets and variables → Actions**.
3. On the **Secrets** tab → **New repository secret**:
   - **Name:** `FIREBASE_SERVICE_ACCOUNT`
   - **Secret:** paste the JSON you copied → **Add secret**.
4. Switch to the **Variables** tab → **New repository variable**:
   - **Name:** `FIREBASE_PROJECT_ID`
   - **Value:** your Project ID from step A5 (e.g. `rivals-cd-4f8a2`) → **Add variable**.

---

## D · Turn it on  (~1 min)

1. In the repo, open the **Actions** tab.
2. Tap the workflow **“Deploy to Firebase Hosting”** → open the most recent run →
   **Re-run all jobs**.
   - (The first automatic run *before* you added the key will show as failed — that's
     expected. This re-run is the one that counts.)
3. Wait for the green check (~1 minute). Your app is now live at:
   ```
   https://YOUR-PROJECT-ID.web.app/
   ```
4. Open that URL on your iPhone → **Share → Add to Home Screen**.

That's it. From now on, any update automatically redeploys — no steps needed.

---

### If something errors
- **Action fails with a permissions error:** in Google Cloud (step B) give the service
  account the **Firebase Hosting Admin** role (IAM & Admin → IAM → find the account → add role).
- **`web.app` page is blank / 404:** make sure the **Variable** value is the Project **ID**
  (not the display name), then re-run the Action.
- Stuck on any screen — screenshot it and send it over, and I'll walk you through.
