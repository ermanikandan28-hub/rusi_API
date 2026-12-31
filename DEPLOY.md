# Deploying Rusi Ragasiyam Home Bakes & Classes

The project is two repositories:

| Repository | What it is | Hosted as |
|---|---|---|
| `rusi_API` | Python (FastAPI) back end, stores admin edits in MongoDB Atlas | Render web service |
| `rusi_Web` | The website (`index.html`, `images/`, `config.js`) | Vercel |

Use the personal address **ermanikandan28@gmail.com** for every account
(GitHub, Render, Vercel, MongoDB Atlas). Do not use a work email or work account.

## Before you start

1. **Change the database password.** In MongoDB Atlas go to *Database Access*,
   edit the database user, and set a new password. Put the new one in `.env`
   as `MONGODB_PASSWORD` and use it in step 1 below.
2. **Allow the host to reach the database.** In Atlas go to *Network Access* >
   *Add IP Address* > *Allow access from anywhere* (`0.0.0.0/0`). Render's free
   plan has no fixed address, so this is required. The database is still
   protected by its username and password.

## 1. Deploy the API (`rusi_API`)

1. Sign in at https://render.com with the personal email and connect the
   personal GitHub account.
2. *New* > *Blueprint* > pick `rusi_API`. Render reads `render.yaml`.
3. Render asks for four secret values. Copy them from `.env` on your computer
   (open it in Notepad):

   | Setting | Value |
   |---|---|
   | `MONGODB_USER` | the Atlas database user name |
   | `MONGODB_PASSWORD` | the new Atlas password |
   | `MONGODB_HOST` | the cluster address, like `clusterrusi.xxxxxxx.mongodb.net` |
   | `ADMIN_PASSWORD_HASH` | everything after `ADMIN_PASSWORD_HASH=` |

4. When it finishes, note the API's address, for example
   `https://rusi-api.onrender.com`. Opening `/api/health` on it should show
   `{"ok":true,...}`.

## 2. Deploy the website (`rusi_Web`)

1. If the API's address is **not** `https://rusi-api.onrender.com`, edit
   `config.js` in `rusi_Web`, set `LIVE_API` to the real address, commit and push.
2. Sign in at https://vercel.com with the personal GitHub account.
3. *Add New* > *Project* > import `rusi_Web`. Leave every setting as it is
   (Framework Preset: *Other*, no build command) and click *Deploy*.
4. Note the website's address, for example `https://rusi-web.vercel.app`.

## 3. Tell the API which website may use it

If the website's address is **not** `https://rusi-web.vercel.app`, open the
`rusi-api` service in Render > *Environment* and set `ALLOWED_ORIGINS` to the
website's real address (no trailing slash). Without this, the page loads but
shows only its built-in content and admin login fails.

## 4. Check it

Open the website, click the lock button and log in. Change a text, then open
the site on your phone: the change should be there.

## Good to know

- **Free plan sleeps.** After 15 minutes without visitors the API sleeps; the
  next visit shows the built-in content for up to a minute until it wakes.
  A paid plan avoids this.
- **Updating.** After changing files in either folder, commit and `git push`;
  Render and Vercel redeploy their part by themselves.
- **Changing the admin password.** Run
  `.venv\Scripts\python set_admin_password.py` in `rusi_API`, then copy the new
  `ADMIN_PASSWORD_HASH` value from `.env` into Render > *Environment*.
- **Your own domain.** Add it to the website in Vercel > *Settings* >
  *Domains*, then add that address to `ALLOWED_ORIGINS` too.

## Running locally

From the `rusi_API` folder, with `rusi_Web` next to it:

```powershell
.venv\Scripts\python -m uvicorn app:app --port 8000
```

Then open http://localhost:8000 - it shows the website and the API together.
