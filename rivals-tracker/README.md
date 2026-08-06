# 🎯 Rivals Cooldown Caller

A phone web-app that **watches your TV through the camera** and **speaks aloud when your Marvel Rivals abilities come off cooldown** — so you can keep your eyes on the fight.

Built for playing on **console (PS5 / Xbox) on a TV**, where you can't run overlay software. You prop your phone up facing the TV, and it does the watching for you.

- No App Store, no Mac, no install required — it runs in **Safari on iPhone**.
- No console/keyboard access needed — it reads the ability icons **from the camera image**.
- Voice callouts (e.g. *“Domain ready”*, *“Ultimate ready”*).

Currently tuned for six heroes: **Iron Man, Squirrel Girl, Namor, The Punisher, Loki, Jubilee**.

---

## How it detects cooldowns

It does **not** try to read the tiny countdown numbers off the TV (unreliable through a camera). Instead:

1. You drag a small box over each ability icon on the TV (one-time **calibration** per hero).
2. When an ability's icon **dims** (you used it), the app starts a countdown using that ability's known cooldown.
3. When the countdown finishes, it **speaks the ability name**.
4. **Ultimates & energy abilities** have no fixed timer, so those are announced when the app **sees the icon light back up**.

Cooldown values are pre-filled from public data but are **editable in-app** (patches change them), and a couple are marked `approx` until you confirm them in-game.

---

## Get it running (one-time, ~3 minutes)

The camera only works over **HTTPS**, so it needs to be hosted. The free way is **GitHub Pages** (this repo already contains everything):

1. On GitHub, go to this repo → **Settings → Pages**.
2. Under **Build and deployment → Source**, choose **Deploy from a branch**.
3. Pick the branch that has this folder (e.g. `main` after you merge, or the
   `claude/marvel-rivals-cooldown-tracker-...` branch) and folder **`/ (root)`**, then **Save**.
4. Wait ~1 minute. Your app URL will be:

   ```
   https://dannytennet.github.io/rivals-tracker/
   ```

5. Open that URL **on your iPhone in Safari**. Tap **Share → Add to Home Screen**
   so it runs full-screen and keeps the screen awake.

> Prefer not to touch your profile site? This lives in the `rivals-tracker/`
> subfolder and never changes your profile `README.md`.

---

## Using it during a match

1. **Prop the phone** on a stand facing the TV. It doesn't need the whole screen —
   just a clear, steady view of the **ability icons** (bottom-right of the game HUD).
2. Open the app, **pick the hero** you're playing, tap **Start**, allow the camera.
3. Tap **🎚️ Calibrate** and **drag a box onto each ability icon**. Drag the yellow
   corner to resize. Tap **Done calibrating**. (Saved per hero — you only do this once
   per TV/phone position.)
4. With all abilities off cooldown, tap **📸 Set “ready” baseline** so it learns what
   “ready” looks like.
5. Play. It'll call out abilities as they come back. Tap **⚙️** to tune:
   - **Cooldown seconds** per ability
   - **Voice** on/off + speed
   - **Detection sensitivity** (raise if it misses activations, lower if it false-triggers)

**Manual fallback:** tap any box (when not calibrating) to start that cooldown by hand.

---

## Tips for reliable detection

- **Steady phone + steady framing.** A tripod/phone stand beats a propped controller box.
- **Avoid glare** on the TV; dim room reflections cause false readings.
- **Recalibrate** if you move the phone or the TV picture shifts.
- If one ability keeps mis-firing, nudge its box fully onto the icon and re-set the baseline.
- Different heroes rebind abilities — edit the **key label** in Settings to match yours (labels are cosmetic; detection is by icon, not key).

---

## Editing / extending

- Hero & cooldown data: [`js/heroes.js`](js/heroes.js) — well-commented; add heroes by
  copying an existing block. Anything you change in-app is stored on the phone and
  overrides the file defaults.
- Detection logic: [`js/app.js`](js/app.js) (`detectTick`, `startCooldown`, `becomeReady`).

### Known limits (v1)
- **Hero is chosen manually** (one tap). Auto-reading the selected hero from the
  screen is a planned enhancement — manual is instant and far more reliable for now.
- Detection is brightness-based; heavy screen flashes (explosions/ults) can occasionally
  mis-trigger. Sensitivity + timers are tuned to minimise this, and it's easily corrected.

---

*Data sources (Season 7, 2026): Marvel Rivals Wiki (fandom & wiki.gg), Mobalytics, Esports.gg. Verify cooldowns against your in-game values.*
