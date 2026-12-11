# Creator Finder

Creator Finder is a local web app for researching YouTube, TikTok, and Instagram creators by topic and preparing individual outreach messages.

## Quick start

You need Git and a running Docker installation with Compose. Docker Desktop includes Compose on Windows and macOS. The commands below use PowerShell on Windows. On macOS or Linux, use `cp .env.example .env` in place of `Copy-Item`. [Install Docker Compose](https://docs.docker.com/compose/install/).

1. Clone the repository and create your local settings file.

   ```powershell
   git clone https://github.com/Bob-Kyle-Rosales/cold-calling.git
   cd cold-calling
   Copy-Item .env.example .env
   ```

2. Leave the credentials blank to start with manual post entry and profile imports. For automatic YouTube and Instagram discovery, fill in the corresponding settings in [Optional integrations](#optional-integrations). Keep credentials in `.env`, which Git ignores.

3. Build and start the app.

   ```powershell
   docker compose -p creator-finder up -d --build
   docker compose -p creator-finder ps
   ```

   The first build uses the official `python:3.13-slim-bookworm` image. If you already have a compatible local Linux Python image, you can set `CREATOR_BASE_IMAGE` in `.env` to use it.

4. Open [Creator Finder](http://localhost:8080). If port 8080 is in use, set `CREATOR_PORT=8081` in `.env`, rerun the start command, and open [Creator Finder on port 8081](http://localhost:8081).
5. Select a campaign. Use **Add post** to save a creator and a matching post, **Import profiles** to add profile URLs, or **Search topics** to run automatic discovery once a provider is configured.

## Optional integrations

| Feature | Settings in `.env` | Setup |
| --- | --- | --- |
| YouTube discovery and public email lookup | `YOUTUBE_API_KEY` | Enable YouTube Data API v3 in Google Cloud, create an API key, and paste it into `.env`. [YouTube API setup](https://developers.google.com/youtube/registering_an_application). |
| Instagram discovery and public profile lookup | `APIFY_TOKEN` | Create a personal API token in Apify Console under **Settings → API & Integrations**. Search and lookup use your Apify account’s usage allowance. [Apify API tokens](https://docs.apify.com/account/api-tokens). |
| Spreadsheet deduplication | `OUTREACH_SHEET_ID`, `OUTREACH_SHEET_GID` | Copy the spreadsheet ID from the URL after `/d/` and the tab ID from `gid=`. The tab must be readable without signing in, with **Name / Username**, **Social Links**, and **Email** as the headers in columns A–C. |
| Prefilled Gmail drafts and direct sending | `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET`, `GMAIL_SENDER`, optional `GMAIL_REDIRECT_URI` | Follow [Connect Gmail](#connect-gmail). The draft preview and copy-to-Gmail flow are available immediately. |

TikTok discovery opens the topic in TikTok for manual review. You can add a matching post or import a profile URL from there.

After editing `.env`, apply the settings with `docker compose -p creator-finder up -d --no-build`. Use **Health check** in Creator Finder to inspect provider configuration and errors from the latest search.

### Connect Gmail

1. Enable the Gmail API in Google Cloud. Configure the OAuth consent screen and create an OAuth client of type **Web application**. If the project is in testing mode, add the sender as a test user.
2. Register the exact redirect URL shown under **Gmail settings** in Creator Finder. With the default port, it is `http://localhost:8080/api/gmail/callback`. With port 8081, it is `http://localhost:8081/api/gmail/callback`. Set `GMAIL_REDIRECT_URI` if you use a different registered localhost URL.
3. In `.env`, set `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET`, and `GMAIL_SENDER` to the OAuth credentials and the address you want to use for outreach. Apply the settings, then select **Gmail settings → Connect Gmail** and sign in as that sender. The app requests Gmail send and signature settings access.
4. For **Open draft in Gmail**, enable the Gmail MCP API for the same Google Cloud project, grant the `https://www.googleapis.com/auth/gmail.drafts.create` scope, and reconnect Gmail. To include your signature in prefilled drafts, set the sender as Gmail’s default **Send mail as** address and select its signature for new messages. [Gmail MCP setup](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server).
5. To verify direct sending, open a creator’s draft and choose **Preview & send with Gmail → Send a test to my own inbox**. Review the test email before sending outreach.

## Update or troubleshoot

Run `git pull --ff-only` followed by `docker compose -p creator-finder up -d --build` to apply a repository update. Use `docker compose -p creator-finder logs --tail 100 app` to inspect startup errors, or open [the local health endpoint](http://localhost:8080/healthz) to check whether the app is responding. Use the configured port if you changed it.

Stop the app with `docker compose -p creator-finder stop`. Compose stores campaign data in the named `outreach-data` volume, so use the same `-p creator-finder` project name when restarting or updating.

## Search and outreach

- Enter up to five comma-separated topics. Each topic uses one YouTube search call, with up to 50 videos on the first page of a new search. Multiple videos from the same channel appear under one creator. Instagram uses Apify to search posts and reels and look up public profiles. Results from finished searches appear while the other topics or platforms are still running. The results summary shows how many creators were loaded before filters and how many were hidden by outreach status. Apify requests use bounded result counts and run times, and the free plan controls its monthly cutoff.
- New YouTube searches prioritize English. The **English audio (YouTube)** filter keeps matching YouTube videos whose default audio is reported as English. An unknown label means the result has no usable audio-language tag. Searches saved before this feature can be run again to fetch audio labels.
- Creator rows show subscriber or follower counts when available. For a manually added creator, enter the count in **Add post manually**.
- **Previous** and **Next** page through loaded creators ten at a time. **Load more from YouTube** looks for ten new creators that pass your filters. It checks up to three additional YouTube pages per click, holds any extra matches for the next click, and reports if it found fewer. Older results may require an extra YouTube search call to recover the first continuation token.
- **Load more from Instagram** requests a larger batch of posts and reels from Apify and merges the results. Apify's free access may stop at its first page. **Load more from TikTok** opens the selected topic in TikTok for manual review and importing.
- For TikTok, click a topic under **Search on TikTok** to open the platform's search in your browser. Use **Add post manually** to bring a matching result into Creator Finder. This flow uses no Apify credits.
- Use **Import profile links** to paste up to 50 YouTube channel, Instagram profile, or TikTok profile URLs, one per line. Enter an optional **Content topic** to tag the new profiles and prefill their draft game. You can mix platforms in a batch. The app skips duplicate, saved, and contacted profiles and keeps imported profiles across restarts. Instagram and YouTube check public business emails. TikTok saves the profile for manual outreach, and you can add a business email when available.
- Creator results include profile and content links. The app shows emails labeled for business in public bios or descriptions and dedicated public business-email fields when supplied. If a YouTube channel description has no business email, the app checks its matching videos and links to the video that supplied the address. **Check channel About** is the manual fallback for YouTube's Business Inquiry Email.
- Use **Add email** or **Edit email** under **Business email** to save an address for that creator. Gmail uses the saved address, and the app keeps it in SQLite across searches and Docker restarts.
- Open **Campaigns** to create or edit a campaign, its default games, its Gmail subject and body, and its shared TikTok and Instagram DM template. Selecting a campaign fills **Search topics**, which you can edit for the current search. Use `{{creator}}`, `{{game}}`, `{{campaign}}`, and `{{platform}}` in templates. Existing `{{content}}` placeholders still work.
- Results, saved searches, and newly added or imported profiles belong to the selected campaign. **Earlier results** shows records saved before the app tracked which campaign a search belonged to.
- Use **Move** on an imported profile to transfer it to another campaign. Existing sent marks stay with the campaign where they were recorded.
- The active campaign supplies the draft template. Choose the game when several matches are available, or enter it for a profile without matching content. Switching campaigns inside a draft applies to that draft and its **Mark sent** action.
- **Hide creators already in the spreadsheet** compares profile and post links, corroborated usernames, and exact business emails from the original result against the linked Medal outreach tab. Creator Finder refreshes the sheet for each **Search**, **Load more**, TikTok search link, and manual add or import. Editing an existing creator’s email updates their outreach address without changing their sheet match. TikTok’s own search page shows its regular results, and Creator Finder filters the posts you bring into the app. The checkbox remembers your choice.
- The Gmail icon opens the draft preview. **Personal note** references a descriptive post title when available. For generic titles, it uses the selected game and introduces the short video idea. You can edit or clear the note. It appears after the greeting in copied, prefilled, and directly sent email. With Gmail draft access, choose **Open draft in Gmail** to open the editable draft with your default signature. Review and send in Gmail, then record the email through the row's **Actions** menu. **Copy message & open Gmail** fills the recipient and subject. Find the logo under **Campaigns → Gmail → Medal logo in Gmail**.
- **Preview & send with Gmail** can send the saved campaign template together with the signature for the configured Gmail address. Review the sender, recipient, subject, and body before clicking **Send email**. A confirmed send marks the email sent for the draft’s campaign. **Send a test to my own inbox** skips outreach tracking.
- The TikTok draft button copies the message and opens the same profile as the creator name. Click **Message** on TikTok and paste the draft. The Instagram draft button copies the message and opens the chat when a chat link is available.
- After sending an email or DM, click **Mark sent** and check the channel. The app records the date for that campaign. Use **Contacted** to view current campaign marks and **Earlier outreach** to view marks saved before campaign tracking. The **Uncontacted** results filter excludes creators with sent marks in any campaign or earlier outreach. Uncheck a channel to correct a campaign mark.
- When a creator joins, select the campaign they joined and type their name or handle in **Contacted → Find creator by name**. The lookup searches creators marked as emailed or messaged across every campaign and earlier outreach. Click **Mark joined** on their row. The **Joined** tab lists creators across all campaigns with the date each was marked. Use **Search joined creators** to filter that list, and **Remove mark** to correct an entry.
- Choose **Contact later** from a row's **Actions** menu to save the creator for follow-up. Open **Contact later** to find them and choose **Remove from Contact later** to clear the flag.
- Choose **Ignore** from **Actions** to hide a creator from current and future results. Open **Results → Filters**, set **Outreach** to **Ignored**, and choose **Restore** on their row. Ignoring a creator preserves their outreach marks.
- Choose **Mark off-topic** from **Actions** to hide a post’s match for one topic in the selected campaign. Open **Results → Filters → Outreach → Off-topic** and choose **Restore match** to show it again.

Campaigns, outreach marks, joined creators, and Contact later entries are stored in SQLite. Docker keeps the database in the named `outreach-data` volume across container recreations. Local Python runs use `.data/outreach.sqlite3` by default.

## Saved data

The main list restores the latest search and its topics from SQLite when you reload the page or restart Docker. Restoration does not call the search providers. If the database is empty, opening the app in a browser that already has older results imports its newest search into the shared database. **Saved results** shows earlier results from this browser with the date they were retrieved. **Add post manually** accepts a post link, creator profile, and topic. It also accepts an optional business email and the TikTok **Message** link copied from a creator profile. YouTube searches remain independent of Apify. The search database uses the same persistent Docker volume as outreach marks. The browser keeps its older archive, manually added posts, and templates in local storage.

## Local development

Run the app directly with Python 3.10 or newer. It uses Python’s standard library and serves the frontend files directly. When running outside Compose, set any integration variables in your shell before starting the app. The default address is [http://127.0.0.1:8080](http://127.0.0.1:8080), and the local database lives under `.data/`.

```powershell
python app.py
```

Run the Python tests and, with Node.js installed, check the frontend syntax in a separate terminal.

```powershell
python -m unittest discover -s tests
node --check public/app.js
```
