# Morning F&O stocks digest

Pulls the daily "stocks to watch" articles from NDTV Profit, CNBC-TV18, Moneycontrol and Zee Business,
keeps the NSE F&O stocks named in each, and publishes one page per day.

## Setup (about 5 minutes)
1. Create a new GitHub repo and upload everything in this folder (keep the `.github` folder).
2. Repo **Settings > Pages**: Source = "Deploy from a branch", Branch = `main`, Folder = `/docs`.
3. Repo **Actions** tab > "Daily stocks digest" > **Run workflow** (first run, by hand).
4. Open the log: each source prints how many articles it found. Your site is at `https://<username>.github.io/<repo>/`.

It then runs automatically Mon-Fri at 9:00 and 11:00 IST.

## Tuning
- A source shows 0 articles: add its RSS URL to `feeds` in `fetch_news.py`.
- A stock isn't recognised (articles use short forms like "HDFC Bk"): add it to `ALIASES`.
