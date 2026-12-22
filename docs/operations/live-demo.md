# Live demo on GitHub Pages

A static copy of the interface with sample data. Visitors can click through it, sort tables, move widgets and start a job
(it replays the output of an earlier one). There is no server behind it: nothing is executed, saved or sent.

## Publish

The workflow `demo.yml` starts Tachyon with invented data, saves the pages and publishes them: on every push to `main`
(not for changes in the documentation only) and every Monday, so that the dates stay current. Nothing of it is stored in the
repository.

1. With a free GitHub plan the repository has to be public.
2. **Settings › Pages › Build and deployment › Source:** choose **GitHub Actions**.
3. Push, or start **Actions › Live demo › Run workflow**. After a few minutes the demo is at
   `https://<user>.github.io/<repository>/`.

GitHub describes this under
[Using custom workflows with GitHub Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages).

## Build it locally

Needs an empty PostgreSQL database, Redis (`TACHYON_REDIS_URL`), Chrome and `pip install playwright`.

```bash
export TACHYON_URL=http://127.0.0.1:8000 TACHYON_USER=demo TACHYON_PASSWORD=... TACHYON_TOTP_SECRET=... CHROME=/usr/bin/google-chrome
python scripts/demo/seed.py            # refuses to run in production or with existing users
python scripts/build_demo.py site      # the server has to be running
```

Never build it from a real system: the pages are saved as the user sees them, including names, hosts and job output.
`DEMO_PAGES` limits the number of pages (default 600).
