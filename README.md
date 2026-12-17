# AI Opportunity Finder

I built this project to keep AI and tech opportunities in one place instead of checking a long list of job sites every day. It focuses on Morocco first, then France, Germany, Canada, the rest of Europe, Qatar, and the UAE. It includes jobs, internships, research roles, PhDs, and freelance opportunities when the sources provide them.

**Repository:** https://github.com/YassineElALAMI/ai-opportunity-finder

## What it does

- Collects public listings from the sources enabled in [`config/websites.json`](config/websites.json). The Sources page also links to sites that need a manual search.
- Matches AI and related topics such as machine learning, LLMs, NLP, computer vision, reinforcement learning, data engineering, and big data. I can change the terms in [`config/keywords.json`](config/keywords.json).
- Lets me filter by opportunity type, country, and other details. Bookmarks, viewed/applied status, hidden listings, and display preferences are saved in my browser.
- Shows listings in Arabic, French, or English. A listing in another language can still appear if it explicitly says English is enough for the work.
- Keeps the original posting link so I can check the requirements and apply on the source site.

This is a discovery tool, not a complete index of every open opportunity. Some sites restrict automated collection, some feeds only expose a recent window, and postings can close between updates. I always check the original listing before applying.

## Run it locally

I use Windows and VS Code. Open this folder in VS Code, then open **Terminal → New Terminal**. Install [Python 3.11](https://www.python.org/downloads/) and [Node.js](https://nodejs.org/) first.

Run the setup once:

```powershell
.\scripts\setup.bat
```

To refresh listings and start the site:

```powershell
.\scripts\start.bat
```

Then open **http://127.0.0.1:5173**. The refresh can take a few minutes. If a source fails, the app can still show the last saved data.

For a quick frontend start using the saved listings:

```powershell
npm.cmd run dev
```

I use `npm.cmd` in PowerShell because some Windows setups block the `npm.ps1` launcher. `npm run dev` works too if PowerShell allows it.

## Check the build and data

```powershell
npm.cmd run build
npm.cmd run preview
.\scripts\run_scraper.bat --validate-config --validate-data
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The preview is usually at **http://127.0.0.1:4173**. To run a collection without starting the site, use `.\scripts\run_scraper.bat`. To test just a couple of sources, use `.\scripts\run_scraper.bat --source mistral-ai --source himalayas`.

## Put it on GitHub

Create an empty **public** repository named `ai-opportunity-finder` at [github.com/new](https://github.com/new). Do not generate a README there because this project already has one. From the VS Code terminal in this folder, run:

```powershell
git init -b main
git add .
git commit -m "Add AI Opportunity Finder"
git remote add origin https://github.com/YassineElALAMI/ai-opportunity-finder.git
git push -u origin main
```

If Git asks for an identity, set `git config --global user.name "Your Name"` and `git config --global user.email "you@example.com"`, then repeat the commit and push.

## Deploy for free

I use [Cloudflare Pages](https://dash.cloudflare.com/?to=/:account/workers-and-pages) for the static site and GitHub Actions for collection.

1. In Cloudflare, create a **Pages** project and import the GitHub repository. Choose `main` as the production branch.
2. Set the build command to `npm run build` and the output directory to `dist`. Leave the root directory blank, then deploy. Cloudflare gives the site a `pages.dev` URL.
3. In the Pages project, go to **Settings → Build → Add deploy hook**. Name it `opportunity-updates`, choose branch `main`, and copy its URL.
4. In GitHub, go to **Settings → Secrets and variables → Actions → New repository secret**. Name the secret `CLOUDFLARE_DEPLOY_HOOK` and paste the hook URL. Keep that URL private.
5. In the repository's **Actions** tab, run **Update opportunities** manually once and check the logs. After that, the workflow is scheduled every six hours. It commits changed data and triggers a new Cloudflare build.

Cloudflare's [Git integration guide](https://developers.cloudflare.com/pages/get-started/git-integration/), [build settings](https://developers.cloudflare.com/pages/configuration/build-configuration/), and [deploy hook guide](https://developers.cloudflare.com/pages/configuration/deploy-hooks/) have the current screen-by-screen instructions. A public GitHub repository keeps the scheduled standard Actions runner usage free; Cloudflare Pages has a monthly free build limit, so I check its usage dashboard if I change the update frequency.

## Where things are

| Path | Purpose |
| --- | --- |
| `src/` | React interface |
| `scraper/` | Collection, matching, ranking, and listing lifecycle |
| `config/websites.json` | Source configuration |
| `config/keywords.json` | Search terms |
| `config/countries.json` | Country preferences and aliases |
| `public/data/` | Listings, source status, and last update shown by the site |
| `.github/workflows/update_jobs.yml` | Scheduled collection and redeployment |

The Sources page is the first place I check when listings look sparse. It shows which collectors ran, how many results they accepted, and whether a source returned an error. A manual source is a link to search myself; it is not an automatic collector.
